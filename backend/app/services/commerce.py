import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.config import settings
from app.guardrails import GuardrailError, GuardrailService
from app.models import (
    AuditLog,
    Cart,
    CartItem,
    Dish,
    DishAllergen,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatus,
    OrderStatusHistory,
    Restaurant,
    User,
    UserAllergen,
    UserProfile,
)
from app.schemas import (
    CartItemResult,
    CartResult,
    DishResult,
    PreviewResult,
    RestaurantResult,
    SearchFilters,
)
from app.services.availability import restaurant_is_available
from app.services.eta import delivery_eta_minutes, haversine_km
from app.services.pricing import PriceBreakdown, calculate_price

HIGH_VALUE_THRESHOLD_PAISE = 200_000


def rupees(paise: int) -> float:
    return paise / 100


def cart_price(cart: Cart) -> PriceBreakdown:
    return calculate_price([(item.unit_price_paise, item.quantity) for item in cart.items])


async def lock_user(session: AsyncSession, user_id: UUID) -> None:
    # Serialize cart and profile writes, including creation of the first active cart.
    if session.get_bind().dialect.name == "sqlite":
        # SQLite has no SELECT FOR UPDATE. Acquire its write lock before reading.
        await session.execute(update(User).where(User.id == user_id).values(is_active=User.is_active))
    else:
        await session.execute(select(User.id).where(User.id == user_id).with_for_update())


async def load_user_context(session: AsyncSession, user_id: UUID):
    profile = (
        await session.execute(
            select(UserProfile)
            .where(UserProfile.user_id == user_id)
            .options(selectinload(UserProfile.allergens).joinedload(UserAllergen.allergen), selectinload(UserProfile.addresses))
        )
    ).scalar_one()
    address = next((item for item in profile.addresses if item.is_default), profile.addresses[0] if profile.addresses else None)
    allergens = {item.allergen.name for item in profile.allergens}
    return profile, address, GuardrailService.normalize_allergens(list(allergens))


def _dish_result(dish: Dish, eta: int | None = None) -> DishResult:
    return DishResult(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=[item.allergen.name for item in dish.allergens],
        price=rupees(dish.price_paise),
        prep_minutes=dish.prep_minutes,
        rating=float(dish.rating),
        eta_minutes=eta,
    )


async def search_restaurants(
    session: AsyncSession, user_id: UUID, filters: SearchFilters, *, for_cart: bool = False,
    dish_id: str | None = None,
) -> list[RestaurantResult]:
    profile, address, profile_allergens = await load_user_context(session, user_id)
    diets = {profile.dietary_preference, filters.dietary_preference} - {None}
    blocked = profile_allergens | GuardrailService.normalize_allergens(filters.allergens)
    city = (address.city if address else profile.city) if for_cart else (filters.city or profile.city)
    cart = await find_active_cart(session, user_id) if for_cart else None
    active = (cart.active_constraints or {}) if cart else {}
    diets.update(active.get("diets", []))
    blocked.update(active.get("allergens", []))
    eta_caps = [cap for cap in (filters.max_eta_minutes, active.get("max_eta_minutes")) if cap is not None]
    budget_caps = [filters.max_price * 100] if filters.max_price is not None else []
    if cart and cart.hard_budget_paise is not None:
        budget_caps.append(cart.hard_budget_paise)
    lines = [(item.unit_price_paise, item.quantity) for item in cart.items] if cart else []
    cart_items = {item.dish_id: item for item in cart.items} if cart else {}
    query = select(Restaurant).where(func.lower(Restaurant.city) == city.lower()).options(
        selectinload(Restaurant.dishes).selectinload(Dish.allergens).joinedload(DishAllergen.allergen)
    )
    if filters.cuisine:
        query = query.where(func.lower(Restaurant.cuisine) == filters.cuisine.lower())
    if filters.min_rating is not None:
        query = query.where(Restaurant.rating >= filters.min_rating)
    if cart and cart.items:
        query = query.where(Restaurant.id == cart.restaurant_id)
    restaurants = (await session.execute(query)).scalars().unique().all()
    results: list[tuple[bool, float, RestaurantResult]] = []
    spice_target = None if filters.spice_level is not None or filters.max_spice_level is not None else profile.prefer_spicy

    def spice_rank(dish: DishResult) -> bool:
        return spice_target is not None and (dish.spice_level >= 3) != spice_target

    for restaurant in restaurants:
        available = restaurant_is_available(restaurant)
        if filters.available_only and not available:
            continue
        distance = None
        if address and address.latitude is not None and address.longitude is not None:
            distance = haversine_km(float(restaurant.latitude), float(restaurant.longitude), float(address.latitude), float(address.longitude))
        matches: list[DishResult] = []
        for dish in restaurant.dishes:
            if dish_id and dish.id != dish_id:
                continue
            if filters.text and filters.text.casefold() not in f"{restaurant.name} {restaurant.cuisine} {dish.name}".casefold():
                continue
            try:
                for diet in diets:
                    GuardrailService.validate_dish(dish, diet, blocked)
            except GuardrailError:
                continue
            price = rupees(dish.price_paise)
            existing = cart_items.get(dish.id)
            if existing and filters.order_quantity and existing.quantity + filters.order_quantity > 50:
                continue
            if filters.min_price is not None and price < filters.min_price:
                continue
            if budget_caps:
                search_total = (
                    calculate_price([*lines, (existing.unit_price_paise if existing else dish.price_paise, filters.order_quantity)]).total
                    if filters.order_quantity is not None else dish.price_paise
                )
                if search_total > min(budget_caps):
                    continue
            if filters.max_spice_level is not None and dish.spice_level > filters.max_spice_level:
                continue
            if filters.spice_level is not None and dish.spice_level < filters.spice_level:
                continue
            eta = delivery_eta_minutes(dish.prep_minutes, distance)
            if eta_caps and eta > min(eta_caps):
                continue
            matches.append(_dish_result(dish, eta))
        if not matches:
            continue
        matches.sort(key=lambda d: (spice_rank(d), -d.rating, d.price, d.eta_minutes or 999, d.id))
        score = float(restaurant.rating) * 10 + float(matches[0].rating) * 5 - (distance or 0)
        results.append(
            (
                spice_rank(matches[0]),
                score,
                RestaurantResult(
                    id=restaurant.id,
                    name=restaurant.name,
                    city=restaurant.city,
                    cuisine=restaurant.cuisine,
                    rating=float(restaurant.rating),
                    open_hours=restaurant.open_hours,
                    available=available,
                    distance_km=round(distance, 2) if distance is not None else None,
                    matching_dishes=matches[:5],
                ),
            )
        )
    results.sort(key=lambda item: (item[0], -item[1], item[2].id))
    return [item[2] for item in results[filters.offset : filters.offset + filters.limit]]


async def get_menu(session: AsyncSession, user_id: UUID, restaurant_id: str, filters: SearchFilters) -> list[DishResult]:
    profile, address, profile_allergens = await load_user_context(session, user_id)
    restaurant = await session.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(404, "Restaurant not found")
    if restaurant.city.lower() != (filters.city or profile.city).lower():
        raise HTTPException(400, "Restaurant is outside the delivery city")
    dishes = (
        await session.execute(
            select(Dish).where(Dish.restaurant_id == restaurant_id).options(selectinload(Dish.allergens).joinedload(DishAllergen.allergen))
        )
    ).scalars().unique().all()
    blocked = profile_allergens | GuardrailService.normalize_allergens(filters.allergens)
    distance = None
    if address and address.latitude is not None and address.longitude is not None:
        distance = haversine_km(float(restaurant.latitude), float(restaurant.longitude), float(address.latitude), float(address.longitude))
    result = []
    for dish in dishes:
        try:
            GuardrailService.validate_dish(dish, profile.dietary_preference, blocked)
            if filters.dietary_preference:
                GuardrailService.validate_dish(dish, filters.dietary_preference, blocked)
        except GuardrailError:
            continue
        price = rupees(dish.price_paise)
        eta = delivery_eta_minutes(dish.prep_minutes, distance)
        if filters.min_price is not None and price < filters.min_price or filters.max_price is not None and price > filters.max_price:
            continue
        if filters.spice_level is not None and dish.spice_level < filters.spice_level:
            continue
        if filters.max_eta_minutes is not None and eta > filters.max_eta_minutes:
            continue
        if filters.max_spice_level is not None and dish.spice_level > filters.max_spice_level:
            continue
        result.append(_dish_result(dish, eta))
    return sorted(result, key=lambda d: (-d.rating, d.price, d.eta_minutes or 999, d.id))


async def find_active_cart(session: AsyncSession, user_id: UUID, *, lock: bool = False) -> Cart | None:
    query = select(Cart).where(Cart.user_id == user_id, Cart.status == "ACTIVE").options(
        selectinload(Cart.items).joinedload(CartItem.dish).selectinload(Dish.allergens).joinedload(DishAllergen.allergen),
        selectinload(Cart.items).joinedload(CartItem.dish).joinedload(Dish.restaurant),
    )
    if lock:
        await lock_user(session, user_id)
        query = query.with_for_update()
    return (await session.execute(query)).scalars().unique().one_or_none()


async def get_active_cart(session: AsyncSession, user_id: UUID, *, create: bool = True, lock: bool = False) -> Cart:
    cart = await find_active_cart(session, user_id, lock=lock)
    if cart is None and create:
        if not lock:
            return await get_active_cart(session, user_id, lock=True)
        cart = Cart(user_id=user_id, items=[])
        session.add(cart)
        await session.flush()
    if cart is None:
        raise HTTPException(404, "Active cart not found")
    return cart


async def view_cart(session: AsyncSession, user_id: UUID) -> CartResult:
    cart = await get_active_cart(session, user_id)
    result = await serialize_cart(session, cart, user_id, validate=True)
    await session.commit()
    return result


async def invalidate_confirmations(session: AsyncSession, cart_id: UUID) -> None:
    await session.execute(delete(OrderConfirmation).where(OrderConfirmation.cart_id == cart_id, OrderConfirmation.used_at.is_(None)))


def bind_cart_constraints(
    cart: Cart, hard_budget_paise: int | None, request_allergens: list[str] | None,
    dietary_preference: str | None, max_eta_minutes: int | None,
) -> None:
    constraints = dict(cart.active_constraints or {})
    if request_allergens:
        constraints["allergens"] = sorted(GuardrailService.normalize_allergens(
            constraints.get("allergens", []) + request_allergens
        ))
    if dietary_preference:
        constraints["diets"] = sorted(set(constraints.get("diets", [])) | {dietary_preference})
    if max_eta_minutes is not None:
        constraints["max_eta_minutes"] = min(constraints.get("max_eta_minutes", max_eta_minutes), max_eta_minutes)
    if hard_budget_paise is not None:
        cart.hard_budget_paise = min(cart.hard_budget_paise, hard_budget_paise) if cart.hard_budget_paise is not None else hard_budget_paise
    cart.active_constraints = constraints


async def mutate_cart(
    session: AsyncSession,
    user_id: UUID,
    dish_id: str,
    quantity: int,
    *,
    hard_budget_paise: int | None = None,
    request_allergens: list[str] | None = None,
    dietary_preference: str | None = None,
    replace_dish_id: str | None = None,
    max_eta_minutes: int | None = None,
    commit: bool = True,
) -> CartResult:
    if not 1 <= quantity <= 50:
        raise GuardrailError("INVALID_QUANTITY", "Quantity must be between 1 and 50")
    cart = await get_active_cart(session, user_id, lock=True)
    profile, address, profile_allergens = await load_user_context(session, user_id)
    dish = (
        await session.execute(
            select(Dish).where(Dish.id == dish_id).options(joinedload(Dish.restaurant), selectinload(Dish.allergens).joinedload(DishAllergen.allergen))
        )
    ).scalars().unique().one_or_none()
    if dish is None:
        raise HTTPException(404, "Dish not found")
    if not restaurant_is_available(dish.restaurant):
        raise GuardrailError("RESTAURANT_CLOSED", "Restaurant is closed")
    if dish.restaurant.city.casefold() != (address.city if address else profile.city).casefold():
        raise GuardrailError("CITY_MISMATCH", "Restaurant does not deliver to the profile city")
    bind_cart_constraints(cart, hard_budget_paise, request_allergens, dietary_preference, max_eta_minutes)
    requested = GuardrailService.normalize_allergens(cart.active_constraints.get("allergens", []))
    diets = cart.active_constraints.get("diets", [])
    GuardrailService.validate_dish(dish, profile.dietary_preference, profile_allergens | requested)
    for diet in diets:
        GuardrailService.validate_dish(dish, diet, profile_allergens | requested)
    if cart.restaurant_id and cart.restaurant_id != dish.restaurant_id:
        raise GuardrailError("MULTI_RESTAURANT_CART", "A cart may contain items from one restaurant")
    cart.restaurant_id = dish.restaurant_id
    if replace_dish_id is not None:
        original = next((item for item in cart.items if item.dish_id == replace_dish_id), None)
        if original is None or dish_id == replace_dish_id:
            raise GuardrailError("INVALID_SWAP", "The original dish must still be in your cart")
        quantity = original.quantity
        cart.items.remove(original)
    item = next((item for item in cart.items if item.dish_id == dish_id), None)
    if item:
        item.quantity += quantity
        if item.quantity > 50:
            raise GuardrailError("INVALID_QUANTITY", "Maximum quantity is 50")
    else:
        cart.items.append(CartItem(cart_id=cart.id, dish_id=dish.id, dish=dish, quantity=quantity, unit_price_paise=dish.price_paise))
    cart.version += 1
    await invalidate_confirmations(session, cart.id)
    await session.flush()
    result = await serialize_cart(session, cart, user_id, validate=True)
    GuardrailService.validate_budget(cart_price(cart).total, cart.hard_budget_paise)
    if result.validation_status != "valid":
        raise GuardrailError("CART_INVALID", "; ".join(result.warnings))
    session.add(AuditLog(user_id=user_id, action="cart.add", resource_type="cart", resource_id=str(cart.id), metadata_json={"dish_id": dish_id, "quantity": quantity}))
    if commit:
        await session.commit()
    return result


async def prepare_order(
    session: AsyncSession, user_id: UUID, dish_id: str, quantity: int, **constraints,
) -> PreviewResult:
    await mutate_cart(session, user_id, dish_id, quantity, **constraints, commit=False)
    return await preview_order(session, user_id)


async def update_cart_item(
    session: AsyncSession, user_id: UUID, dish_id: str, quantity: int, *,
    hard_budget_paise: int | None = None, request_allergens: list[str] | None = None,
    dietary_preference: str | None = None, max_eta_minutes: int | None = None,
) -> CartResult:
    if not 1 <= quantity <= 50:
        raise GuardrailError("INVALID_QUANTITY", "Quantity must be between 1 and 50")
    cart = await get_active_cart(session, user_id, lock=True)
    item = next((item for item in cart.items if item.dish_id == dish_id), None)
    if item is None:
        raise HTTPException(404, "Cart item not found")
    increasing = quantity > item.quantity
    previous_constraints, previous_budget = cart.active_constraints, cart.hard_budget_paise
    bind_cart_constraints(cart, hard_budget_paise, request_allergens, dietary_preference, max_eta_minutes)
    item.quantity = quantity
    cart.version += 1
    await invalidate_confirmations(session, cart.id)
    await session.flush()
    result = await serialize_cart(session, cart, user_id, validate=True)
    if increasing or previous_constraints != cart.active_constraints or previous_budget != cart.hard_budget_paise:
        GuardrailService.validate_budget(cart_price(cart).total, cart.hard_budget_paise)
        if result.validation_status != "valid":
            raise GuardrailError("CART_INVALID", "; ".join(result.warnings))
    await session.commit()
    return result


async def remove_cart_item(session: AsyncSession, user_id: UUID, dish_id: str) -> CartResult:
    cart = await get_active_cart(session, user_id, lock=True)
    item = next((item for item in cart.items if item.dish_id == dish_id), None)
    if item is None:
        raise HTTPException(404, "Cart item not found")
    await session.delete(item)
    cart.version += 1
    await invalidate_confirmations(session, cart.id)
    await session.flush()
    await session.refresh(cart, ["items"])
    if not cart.items:
        cart.restaurant_id = None
    result = await serialize_cart(session, cart, user_id, validate=True)
    await session.commit()
    return result


async def clear_cart(session: AsyncSession, user_id: UUID) -> CartResult:
    cart = await get_active_cart(session, user_id, lock=True)
    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.version += 1
    cart.hard_budget_paise = None
    cart.active_constraints = {}
    await invalidate_confirmations(session, cart.id)
    await session.flush()
    await session.refresh(cart, ["items"])
    result = await serialize_cart(session, cart, user_id, validate=True)
    await session.commit()
    return result


async def update_order_preferences(
    session: AsyncSession,
    user_id: UUID,
    *,
    hard_budget_paise: int | None = None,
    allergens: list[str] | None = None,
    dietary_preference: str | None = None,
    retain_constraints: bool = False,
    max_eta_minutes: int | None = None,
) -> CartResult:
    cart = await get_active_cart(session, user_id, lock=True)
    constraints = dict(cart.active_constraints or {})
    if allergens is not None:
        existing = set(constraints.get("allergens", [])) if retain_constraints else set()
        constraints["allergens"] = sorted(existing | GuardrailService.normalize_allergens(allergens))
    if dietary_preference:
        constraints["diets"] = sorted(set(constraints.get("diets", [])) | {dietary_preference})
    if max_eta_minutes is not None:
        constraints["max_eta_minutes"] = min(constraints.get("max_eta_minutes", max_eta_minutes), max_eta_minutes)
    cart.active_constraints = constraints
    if not retain_constraints or cart.hard_budget_paise is None:
        cart.hard_budget_paise = hard_budget_paise
    elif hard_budget_paise is not None:
        cart.hard_budget_paise = min(cart.hard_budget_paise, hard_budget_paise)
    cart.version += 1
    await invalidate_confirmations(session, cart.id)
    result = await serialize_cart(session, cart, user_id, validate=True)
    if result.validation_status != "valid" and not retain_constraints:
        await session.rollback()
        raise GuardrailError("CONSTRAINT_CONFLICT", "; ".join(result.warnings))
    await session.commit()
    return result


async def serialize_cart(session: AsyncSession, cart: Cart, user_id: UUID, *, validate: bool) -> CartResult:
    profile, address, profile_allergens = await load_user_context(session, user_id)
    active_allergens = GuardrailService.normalize_allergens((cart.active_constraints or {}).get("allergens", []))
    blocked = profile_allergens | active_allergens
    warnings: list[str] = []
    valid = True
    max_eta = None
    items: list[CartItemResult] = []
    for item in cart.items:
        try:
            if validate:
                GuardrailService.validate_dish(item.dish, profile.dietary_preference, blocked)
                for diet in (cart.active_constraints or {}).get("diets", []):
                    GuardrailService.validate_dish(item.dish, diet, blocked)
        except GuardrailError as exc:
            valid = False
            warnings.append(str(exc))
        restaurant = item.dish.restaurant if item.dish.restaurant else await session.get(Restaurant, item.dish.restaurant_id)
        city = address.city if address else profile.city
        if restaurant.city.casefold() != city.casefold():
            valid = False
            warnings.append(f"{restaurant.name} does not deliver to {city}")
        if not restaurant_is_available(restaurant):
            valid = False
            warnings.append(f"{restaurant.name} is currently closed")
        distance = None
        if address and address.latitude is not None and address.longitude is not None:
            distance = haversine_km(float(restaurant.latitude), float(restaurant.longitude), float(address.latitude), float(address.longitude))
        eta = delivery_eta_minutes(item.dish.prep_minutes, distance)
        max_eta = max(max_eta or 0, eta)
        items.append(CartItemResult(
            id=item.id,
            dish_id=item.dish_id,
            dish_name=item.dish.name,
            restaurant_id=item.dish.restaurant_id,
            quantity=item.quantity,
            unit_price=rupees(item.unit_price_paise),
            line_total=rupees(item.unit_price_paise * item.quantity),
            spice_level=item.dish.spice_level,
            allergens=[value.allergen.name for value in item.dish.allergens],
            veg_type=item.dish.veg_type,
        ))
    prices = cart_price(cart)
    eta_cap = (cart.active_constraints or {}).get("max_eta_minutes")
    if max_eta is not None and eta_cap is not None and max_eta > eta_cap:
        valid = False
        warnings.append(f"Estimated delivery exceeds the requested {eta_cap} minutes")
    if cart.hard_budget_paise is not None and prices.total > cart.hard_budget_paise:
        valid = False
        warnings.append("Cart exceeds the explicit hard budget")
    return CartResult(
        id=cart.id,
        version=cart.version,
        items=items,
        subtotal=rupees(prices.subtotal),
        service_fee=rupees(prices.service_fee),
        delivery_fee=rupees(prices.delivery_fee),
        tax=rupees(prices.tax),
        total=rupees(prices.total),
        hard_budget=rupees(cart.hard_budget_paise) if cart.hard_budget_paise is not None else None,
        remaining_budget=rupees(cart.hard_budget_paise - prices.total) if cart.hard_budget_paise is not None else None,
        estimated_delivery_minutes=max_eta,
        validation_status="valid" if valid else "invalid",
        warnings=sorted(set(warnings)),
    )


def cart_hash(cart: Cart, total_paise: int, address: dict, constraints: dict) -> str:
    canonical = {
        "cart_id": str(cart.id),
        "version": cart.version,
        "items": sorted((item.dish_id, item.quantity, item.unit_price_paise) for item in cart.items),
        "total_paise": total_paise,
        "address": address,
        "constraints": constraints,
    }
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def address_snapshot(address) -> dict:
    return {"id": str(address.id), "address": address.address, "city": address.city, "latitude": float(address.latitude) if address.latitude is not None else None, "longitude": float(address.longitude) if address.longitude is not None else None}


async def preview_order(session: AsyncSession, user_id: UUID) -> PreviewResult:
    cart = await get_active_cart(session, user_id, lock=True)
    if not cart.items:
        raise GuardrailError("EMPTY_CART", "Cannot preview an empty cart")
    result = await serialize_cart(session, cart, user_id, validate=True)
    if result.validation_status != "valid":
        raise GuardrailError("CART_INVALID", "; ".join(result.warnings))
    _, address, _ = await load_user_context(session, user_id)
    if address is None:
        raise GuardrailError("ADDRESS_REQUIRED", "A delivery address is required")
    address_data = address_snapshot(address)
    total_paise = cart_price(cart).total
    digest = cart_hash(cart, total_paise, address_data, cart.active_constraints or {})
    await invalidate_confirmations(session, cart.id)
    confirmation = OrderConfirmation(
        id=secrets.token_urlsafe(32), user_id=user_id, cart_id=cart.id, cart_hash=digest,
        total_paise=total_paise, address_snapshot=address_data, constraints_snapshot=cart.active_constraints or {},
        expires_at=datetime.now(UTC) + timedelta(seconds=settings.confirmation_ttl_seconds), stage=1,
    )
    session.add(confirmation)
    await session.commit()
    return PreviewResult(cart=result, delivery_address=address_data, confirmation_id=confirmation.id, expires_at=confirmation.expires_at, additional_confirmation_required=total_paise > HIGH_VALUE_THRESHOLD_PAISE)


async def create_high_value_confirmation(session: AsyncSession, user_id: UUID, primary_id: str) -> OrderConfirmation:
    await lock_user(session, user_id)
    primary = await session.get(OrderConfirmation, primary_id)
    primary_expiry = primary.expires_at.replace(tzinfo=UTC) if primary and primary.expires_at.tzinfo is None else (primary.expires_at if primary else None)
    if primary is None or primary.user_id != user_id or primary.stage != 1 or primary.used_at is not None or primary_expiry <= datetime.now(UTC):
        raise GuardrailError("INVALID_CONFIRMATION", "Primary confirmation is invalid or expired")
    if primary.total_paise <= HIGH_VALUE_THRESHOLD_PAISE:
        raise GuardrailError("HIGH_VALUE_NOT_REQUIRED", "Additional confirmation is only required above ₹2,000")
    confirmation = OrderConfirmation(
        id=secrets.token_urlsafe(32), user_id=user_id, cart_id=primary.cart_id, cart_hash=primary.cart_hash,
        total_paise=primary.total_paise, address_snapshot=primary.address_snapshot,
        constraints_snapshot=primary.constraints_snapshot, expires_at=primary.expires_at, stage=2,
    )
    session.add(confirmation)
    await session.commit()
    return confirmation


async def place_order(session: AsyncSession, user_id: UUID, confirmation_id: str, idempotency_key: str, high_value_id: str | None = None) -> Order:
    await lock_user(session, user_id)
    existing = (await session.execute(select(Order).where(Order.user_id == user_id, Order.idempotency_key == idempotency_key).options(selectinload(Order.items), selectinload(Order.history)))).scalar_one_or_none()
    if existing:
        return existing
    confirmation = (await session.execute(select(OrderConfirmation).where(OrderConfirmation.id == confirmation_id).with_for_update())).scalar_one_or_none()
    now = datetime.now(UTC)
    if confirmation is None or confirmation.user_id != user_id or confirmation.stage != 1:
        raise GuardrailError("INVALID_CONFIRMATION", "Confirmation does not belong to this user")
    if confirmation.used_at is not None:
        raise GuardrailError("CONFIRMATION_REPLAY", "Confirmation has already been used")
    confirmation_expiry = confirmation.expires_at.replace(tzinfo=UTC) if confirmation.expires_at.tzinfo is None else confirmation.expires_at
    if confirmation_expiry <= now:
        raise GuardrailError("CONFIRMATION_EXPIRED", "Confirmation has expired")
    cart = await get_active_cart(session, user_id, lock=True)
    result = await serialize_cart(session, cart, user_id, validate=True)
    if result.validation_status != "valid":
        raise GuardrailError("CART_INVALID", "; ".join(result.warnings))
    prices = cart_price(cart)
    _, address, _ = await load_user_context(session, user_id)
    if address is None or address_snapshot(address) != confirmation.address_snapshot:
        raise GuardrailError("ADDRESS_CHANGED", "Delivery address changed after preview")
    current_hash = cart_hash(cart, prices.total, address_snapshot(address), cart.active_constraints or {})
    if current_hash != confirmation.cart_hash or prices.total != confirmation.total_paise:
        raise GuardrailError("CART_CHANGED", "Cart changed after preview")
    high_confirmation = None
    if confirmation.total_paise > HIGH_VALUE_THRESHOLD_PAISE:
        if not high_value_id:
            raise GuardrailError("HIGH_VALUE_CONFIRMATION_REQUIRED", "A second confirmation is required above ₹2,000")
        high_confirmation = (await session.execute(select(OrderConfirmation).where(OrderConfirmation.id == high_value_id).with_for_update())).scalar_one_or_none()
        high_expiry = high_confirmation.expires_at.replace(tzinfo=UTC) if high_confirmation and high_confirmation.expires_at.tzinfo is None else (high_confirmation.expires_at if high_confirmation else None)
        if high_confirmation is None or high_confirmation.user_id != user_id or high_confirmation.stage != 2 or high_confirmation.cart_hash != confirmation.cart_hash or high_confirmation.used_at is not None or high_expiry <= now:
            raise GuardrailError("INVALID_HIGH_VALUE_CONFIRMATION", "High-value confirmation is invalid")
    order = await record_simulated_order(
        session, user_id, cart.restaurant_id, prices, confirmation.address_snapshot,
        result.estimated_delivery_minutes or 30, idempotency_key,
        [(item.dish, item.quantity, item.unit_price_paise) for item in cart.items],
    )
    confirmation.used_at = now
    if high_confirmation:
        high_confirmation.used_at = now
    cart.status = "ORDERED"
    await session.commit()
    return await get_order(session, user_id, order.id)


async def record_simulated_order(
    session: AsyncSession, user_id: UUID, restaurant_id: str, prices: PriceBreakdown,
    address: dict, eta: int, idempotency_key: str, lines: list[tuple[Dish, int, int]],
) -> Order:
    order = Order(
        user_id=user_id, restaurant_id=restaurant_id, status=OrderStatus.PLACED,
        subtotal_paise=prices.subtotal, fees_paise=prices.service_fee + prices.delivery_fee,
        tax_paise=prices.tax, total_paise=prices.total, delivery_address=address,
        estimated_delivery_at=datetime.now(UTC) + timedelta(minutes=eta), idempotency_key=idempotency_key,
    )
    session.add(order)
    await session.flush()
    for dish, quantity, unit_price in lines:
        session.add(OrderItem(
            order_id=order.id, dish_id=dish.id, dish_name=dish.name, quantity=quantity,
            unit_price_paise=unit_price, allergen_snapshot=[x.allergen.name for x in dish.allergens],
            dietary_snapshot={"veg_type": dish.veg_type, "jain_friendly": dish.jain_friendly},
        ))
    session.add(OrderStatusHistory(order_id=order.id, status=OrderStatus.PLACED))
    session.add(AuditLog(
        user_id=user_id, action="order.place", resource_type="order",
        resource_id=str(order.id), metadata_json={"total_paise": prices.total},
    ))
    return order


async def get_order(session: AsyncSession, user_id: UUID, order_id: UUID) -> Order:
    order = (await session.execute(select(Order).where(Order.id == order_id, Order.user_id == user_id).options(selectinload(Order.items), selectinload(Order.history)))).scalar_one_or_none()
    if order is None:
        raise HTTPException(404, "Order not found")
    return order


async def cancel_order(session: AsyncSession, user_id: UUID, order_id: UUID) -> Order:
    updated = await session.execute(
        update(Order)
        .where(Order.id == order_id, Order.user_id == user_id, Order.status.in_([OrderStatus.PLACED, OrderStatus.ACCEPTED]))
        .values(status=OrderStatus.CANCELLED)
        .returning(Order.id)
    )
    if updated.scalar_one_or_none() is None:
        await get_order(session, user_id, order_id)
        raise GuardrailError("CANCELLATION_NOT_ALLOWED", "Orders can only be cancelled before preparation")
    session.add(OrderStatusHistory(order_id=order_id, status=OrderStatus.CANCELLED))
    await session.commit()
    return await get_order(session, user_id, order_id)
