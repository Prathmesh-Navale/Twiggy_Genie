from dataclasses import asdict, dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.guardrails import GuardrailError, GuardrailService
from app.models import Dish, DishAllergen, Restaurant, UserProfile
from app.models.groups import GroupCart, GroupItem
from app.services.availability import restaurant_is_available
from app.services.commerce import load_user_context, lock_user, rupees
from app.services.eta import delivery_eta_minutes, haversine_km
from app.services.pricing import PriceBreakdown, calculate_price


@dataclass
class GroupQuote:
    lines: list[tuple[GroupItem, Dish]]
    prices: PriceBreakdown
    eta: int | None
    warnings: list[str]
    profiles: dict[UUID, UserProfile]

    def state(self, group: GroupCart) -> dict:
        # Private fingerprint inputs are stored server-side only.
        return {
            "version": group.version,
            "lines": [[str(item.owner_id), dish.id, item.quantity, dish.price_paise] for item, dish in self.lines],
            "price": asdict(self.prices),
            "eta": self.eta,
            "preferences": {str(user_id): profile.preference_version for user_id, profile in self.profiles.items()},
        }

    def totals(self) -> dict:
        return {
            "subtotal": rupees(self.prices.subtotal), "service_fee": rupees(self.prices.service_fee),
            "delivery_fee": rupees(self.prices.delivery_fee), "tax": rupees(self.prices.tax),
            "total": rupees(self.prices.total), "estimated_delivery_minutes": self.eta,
        }


async def catalog(session: AsyncSession, restaurant_id: str) -> dict[str, Dish]:
    dishes = await session.scalars(
        select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.name, Dish.id)
        .options(selectinload(Dish.allergens).joinedload(DishAllergen.allergen))
    )
    return {dish.id: dish for dish in dishes}


def distance_to_group(group: GroupCart, restaurant: Restaurant) -> float | None:
    lat, lng = group.address["latitude"], group.address["longitude"]
    if lat is None or lng is None:
        return None
    return haversine_km(float(restaurant.latitude), float(restaurant.longitude), lat, lng)


async def quote(session: AsyncSession, group: GroupCart, *, lock_profiles: bool = False) -> GroupQuote:
    items = (await session.scalars(
        select(GroupItem).where(GroupItem.group_id == group.id).order_by(GroupItem.owner_id, GroupItem.dish_id)
    )).all()
    profiles, restrictions = {}, {}
    owners = sorted({item.owner_id for item in items} | {group.organizer_id})
    if lock_profiles:
        for owner in owners:
            await lock_user(session, owner)
    for owner in owners:
        profile, _, allergens = await load_user_context(session, owner)
        profiles[owner], restrictions[owner] = profile, allergens

    restaurant = await session.get(Restaurant, group.restaurant_id)
    dishes = await catalog(session, group.restaurant_id)
    group_allergens = set(group.exclusions)
    distance = distance_to_group(group, restaurant)
    warnings = set()
    lines = []
    eta = None
    if not restaurant_is_available(restaurant):
        warnings.add("The restaurant is currently closed.")
    if restaurant.city.casefold() != group.address["city"].casefold():
        warnings.add("The restaurant does not deliver to the group address city.")
    for item in items:
        dish = dishes[item.dish_id]
        lines.append((item, dish))
        eta = max(eta or 0, delivery_eta_minutes(dish.prep_minutes, distance))
        try:
            GuardrailService.validate_dish(dish, "nonveg", group_allergens)
        except GuardrailError:
            warnings.add(f"{dish.name} conflicts with a group exclusion.")
        try:
            GuardrailService.validate_dish(dish, profiles[item.owner_id].dietary_preference, restrictions[item.owner_id])
        except GuardrailError:
            warnings.add(f"{dish.name} conflicts with its owner's food restrictions.")
    prices = calculate_price([(dish.price_paise, item.quantity) for item, dish in lines])
    if prices.total > group.budget_paise:
        warnings.add("The group total including fees and tax exceeds the group budget.")
    if eta is not None and eta > group.max_eta_minutes:
        warnings.add(f"Estimated delivery exceeds the group limit of {group.max_eta_minutes} minutes.")
    return GroupQuote(lines, prices, eta, sorted(warnings), profiles)
