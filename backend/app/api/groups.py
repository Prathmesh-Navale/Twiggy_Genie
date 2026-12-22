import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.commerce import order_result
from app.core.config import settings
from app.core.database import get_session
from app.core.security import get_current_user
from app.guardrails import GuardrailError, GuardrailService
from app.models import Dish, Order, Restaurant, User, UserProfile
from app.models.groups import GroupCart, GroupEdit, GroupInvite, GroupItem, GroupMember
from app.services import commerce, groups

router = APIRouter(prefix="/api/groups", tags=["group ordering"])
Session = Annotated[AsyncSession, Depends(get_session)]
Actor = Annotated[User, Depends(get_current_user)]


class GroupSettings(BaseModel):
    address: str = Field(min_length=5, max_length=500)
    city: str = Field(min_length=2, max_length=80)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    budget: int = Field(ge=1, le=100_000)
    max_eta_minutes: int = Field(ge=1, le=300)
    exclusions: list[Annotated[str, StringConstraints(min_length=1, max_length=60)]] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_coordinates(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Supply both coordinates or neither")
        return self


class CreateGroup(GroupSettings):
    id: UUID
    restaurant_id: str = Field(min_length=1, max_length=8)


class EditGroup(GroupSettings):
    version: int = Field(ge=1)


class ItemEdit(BaseModel):
    request_id: UUID
    version: int = Field(ge=1)
    owner_id: UUID | None = None
    quantity: int = Field(ge=0, le=50)


class InviteRequest(BaseModel):
    minutes: int = Field(60, ge=1, le=1440)


class JoinRequest(BaseModel):
    token: str = Field(min_length=32, max_length=100)


class ReviewRequest(BaseModel):
    version: int = Field(ge=1)


class ApprovalRequest(BaseModel):
    confirmation_id: str = Field(min_length=1, max_length=80)


class PlaceRequest(ApprovalRequest):
    idempotency_key: UUID
    high_value_confirmation_id: str | None = Field(None, max_length=80)


def utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def load_group(session: AsyncSession, group_id: UUID, *, lock: bool = False) -> GroupCart:
    if lock and session.get_bind().dialect.name == "sqlite":
        await session.execute(update(GroupCart).where(GroupCart.id == group_id).values(version=GroupCart.version))
    query = select(GroupCart).where(GroupCart.id == group_id)
    group = await session.scalar(query.with_for_update() if lock else query)
    if group is None:
        raise HTTPException(404, "Group not found")
    return group


async def require_member(session: AsyncSession, group: GroupCart, actor: User) -> None:
    if await session.get(GroupMember, (group.id, actor.id)) is None:
        raise HTTPException(404, "Group not found")


def require_organizer(group: GroupCart, actor: User) -> None:
    if group.organizer_id != actor.id:
        raise HTTPException(403, "Only the organizer can manage or confirm the group order")


def require_open(group: GroupCart, version: int | None = None) -> None:
    if group.order_id is not None:
        raise HTTPException(409, "This group has already placed its order")
    if version is not None and group.version != version:
        raise HTTPException(409, "The group changed. Refresh before editing or reviewing.")


def changed(group: GroupCart) -> None:
    group.version += 1
    group.checkout = None


async def apply_settings(session: AsyncSession, group: GroupCart, settings_input: GroupSettings) -> None:
    restaurant = await session.get(Restaurant, group.restaurant_id)
    if restaurant is None:
        raise HTTPException(404, "Restaurant not found")
    if restaurant.city.casefold() != settings_input.city.strip().casefold():
        raise HTTPException(422, "Choose a delivery address in the restaurant's city")
    group.address = {
        "address": settings_input.address.strip(), "city": restaurant.city,
        "latitude": settings_input.latitude, "longitude": settings_input.longitude,
    }
    group.exclusions = sorted(GuardrailService.normalize_allergens(settings_input.exclusions))
    group.budget_paise = settings_input.budget * 100
    group.max_eta_minutes = settings_input.max_eta_minutes


async def view(session: AsyncSession, group: GroupCart, actor: User) -> dict:
    result = await groups.quote(session, group)
    restaurant = await session.get(Restaurant, group.restaurant_id)
    members = dict((await session.execute(
        select(UserProfile.user_id, UserProfile.name).join(GroupMember, GroupMember.user_id == UserProfile.user_id)
        .where(GroupMember.group_id == group.id).order_by(UserProfile.name, UserProfile.user_id)
    )).all())
    removals = (await session.scalars(
        select(GroupEdit).where(GroupEdit.group_id == group.id)
        .order_by(GroupEdit.created_at.desc(), GroupEdit.request_id).limit(30)
    )).all()
    return {
        "id": group.id, "version": group.version, "restaurant_id": restaurant.id, "restaurant": restaurant.name,
        "organizer": group.organizer_id == actor.id, "organizer_id": group.organizer_id, "viewer_id": actor.id,
        "address": group.address if group.organizer_id == actor.id else None,
        "budget": commerce.rupees(group.budget_paise), "max_eta_minutes": group.max_eta_minutes,
        "exclusions": group.exclusions,
        "members": [{"id": user_id, "name": name} for user_id, name in members.items()],
        "items": [{
            "dish_id": dish.id, "name": dish.name, "owner_id": item.owner_id, "quantity": item.quantity,
            "unit_price": commerce.rupees(dish.price_paise), "line_total": commerce.rupees(dish.price_paise * item.quantity),
        } for item, dish in result.lines],
        "removals": [{
            "id": edit.request_id, "actor_id": edit.actor_id, "owner_id": edit.payload["owner_id"],
            "dish_name": edit.payload["removed_dish"], "at": utc(edit.created_at),
            "actor_name": edit.payload.get("actor_name"), "owner_name": edit.payload.get("owner_name"),
        } for edit in removals if edit.payload.get("removed_dish")],
        "totals": group.checkout.get("totals", result.totals()) if group.order_id else result.totals(),
        "warnings": [] if group.order_id else result.warnings, "order_id": group.order_id,
    }


@router.get("")
async def list_groups(actor: Actor, session: Session):
    rows = (await session.execute(
        select(GroupCart.id, Restaurant.name, GroupCart.order_id)
        .join(GroupMember, GroupMember.group_id == GroupCart.id)
        .join(Restaurant, Restaurant.id == GroupCart.restaurant_id)
        .where(GroupMember.user_id == actor.id).order_by(Restaurant.name, GroupCart.id)
    )).all()
    return [{"id": group_id, "restaurant": name, "order_id": order_id} for group_id, name, order_id in rows]


@router.post("")
async def create_group(request: CreateGroup, actor: Actor, session: Session):
    await commerce.lock_user(session, actor.id)
    group = await session.get(GroupCart, request.id)
    if group is not None:
        await require_member(session, group, actor)
        require_organizer(group, actor)
        return await view(session, group, actor)
    group = GroupCart(id=request.id, restaurant_id=request.restaurant_id, organizer_id=actor.id)
    await apply_settings(session, group, request)
    session.add(group)
    await session.flush()
    session.add(GroupMember(group_id=group.id, user_id=actor.id))
    await session.flush()
    response = await view(session, group, actor)
    await session.commit()
    return response


@router.get("/{group_id}")
async def read_group(group_id: UUID, actor: Actor, session: Session):
    group = await load_group(session, group_id)
    await require_member(session, group, actor)
    return await view(session, group, actor)


@router.patch("/{group_id}")
async def edit_group(group_id: UUID, request: EditGroup, actor: Actor, session: Session):
    group = await load_group(session, group_id, lock=True)
    await require_member(session, group, actor)
    require_organizer(group, actor)
    require_open(group, request.version)
    await apply_settings(session, group, request)
    changed(group)
    response = await view(session, group, actor)
    await session.commit()
    return response


@router.post("/{group_id}/invites")
async def create_invite(group_id: UUID, request: InviteRequest, actor: Actor, session: Session):
    group = await load_group(session, group_id, lock=True)
    await require_member(session, group, actor)
    require_organizer(group, actor)
    require_open(group)
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(minutes=request.minutes)
    session.add(GroupInvite(digest=digest(token), group_id=group.id, expires_at=expires))
    await session.commit()
    return {"token": token, "expires_at": expires}


@router.delete("/{group_id}/invites")
async def revoke_invites(group_id: UUID, actor: Actor, session: Session):
    group = await load_group(session, group_id, lock=True)
    await require_member(session, group, actor)
    require_organizer(group, actor)
    await session.execute(update(GroupInvite).where(
        GroupInvite.group_id == group.id, GroupInvite.revoked_at.is_(None),
    ).values(revoked_at=datetime.now(UTC)))
    await session.commit()
    return {"revoked": True}


@router.post("/{group_id}/join")
async def join_group(group_id: UUID, request: JoinRequest, actor: Actor, session: Session):
    group = await load_group(session, group_id, lock=True)
    if await session.get(GroupMember, (group.id, actor.id)) is not None:
        return await view(session, group, actor)
    invite = await session.get(GroupInvite, digest(request.token))
    if invite is None or invite.group_id != group.id or invite.revoked_at is not None or utc(invite.expires_at) <= datetime.now(UTC):
        raise HTTPException(404, "Invite is invalid, expired, or revoked")
    require_open(group)
    members = (await session.scalars(select(GroupMember.user_id).where(GroupMember.group_id == group.id))).all()
    if len(members) >= 50:
        raise HTTPException(409, "This group has reached its member limit")
    session.add(GroupMember(group_id=group.id, user_id=actor.id))
    changed(group)
    await session.flush()
    response = await view(session, group, actor)
    await session.commit()
    return response


@router.delete("/{group_id}/members/{member_id}")
async def remove_member(group_id: UUID, member_id: UUID, actor: Actor, session: Session):
    group = await load_group(session, group_id, lock=True)
    await require_member(session, group, actor)
    if member_id != actor.id:
        require_organizer(group, actor)
    require_open(group)
    if member_id == group.organizer_id:
        raise HTTPException(409, "The organizer cannot leave their group")
    member = await session.get(GroupMember, (group.id, member_id))
    if member is not None:
        await session.execute(delete(GroupItem).where(GroupItem.group_id == group.id, GroupItem.owner_id == member_id))
        await session.delete(member)
        changed(group)
    await session.commit()
    return {"removed": True}


@router.get("/{group_id}/menu")
async def group_menu(group_id: UUID, actor: Actor, session: Session):
    group = await load_group(session, group_id)
    await require_member(session, group, actor)
    profile, _, allergens = await commerce.load_user_context(session, actor.id)
    allergens.update(group.exclusions)
    restaurant = await session.get(Restaurant, group.restaurant_id)
    distance = groups.distance_to_group(group, restaurant)
    result = []
    for dish in (await groups.catalog(session, group.restaurant_id)).values():
        try:
            GuardrailService.validate_dish(dish, profile.dietary_preference, allergens)
        except GuardrailError:
            continue
        eta = groups.delivery_eta_minutes(dish.prep_minutes, distance)
        if eta <= group.max_eta_minutes:
            result.append(commerce._dish_result(dish, eta))
    return result


@router.patch("/{group_id}/items/{dish_id}")
async def edit_item(group_id: UUID, dish_id: str, request: ItemEdit, actor: Actor, session: Session):
    group = await load_group(session, group_id, lock=True)
    await require_member(session, group, actor)
    owner_id = request.owner_id or actor.id
    if owner_id != actor.id and (group.organizer_id != actor.id or request.quantity != 0):
        raise HTTPException(403, "Only the owner can change this quantity")
    payload = {"dish_id": dish_id, "owner_id": str(owner_id), "quantity": request.quantity, "version": request.version}
    receipt = await session.get(GroupEdit, (group.id, actor.id, request.request_id))
    if receipt:
        if any(receipt.payload.get(key) != value for key, value in payload.items()):
            raise HTTPException(409, "Request ID already belongs to another edit")
        return await view(session, group, actor)
    require_open(group, request.version)
    dish = await session.get(Dish, dish_id)
    if dish is None or dish.restaurant_id != group.restaurant_id:
        raise HTTPException(404, "Dish not found on this group's menu")
    item = await session.get(GroupItem, (group.id, owner_id, dish_id))
    previous = item.quantity if item else 0
    if request.quantity != previous:
        if request.quantity == 0:
            await session.delete(item)
            payload["removed_dish"] = dish.name
            payload["actor_name"] = (await session.get(UserProfile, actor.id)).name
            payload["owner_name"] = (await session.get(UserProfile, owner_id)).name
        elif item:
            item.quantity = request.quantity
        else:
            session.add(GroupItem(group_id=group.id, owner_id=owner_id, dish_id=dish_id, quantity=request.quantity))
        changed(group)
    session.add(GroupEdit(group_id=group.id, actor_id=actor.id, request_id=request.request_id, payload=payload))
    await session.flush()
    if request.quantity > previous:
        result = await groups.quote(session, group, lock_profiles=True)
        if result.warnings:
            raise GuardrailError("GROUP_INVALID", " ".join(result.warnings))
    response = await view(session, group, actor)
    await session.commit()
    return response


async def authorized_checkout(session: AsyncSession, group_id: UUID, actor: User) -> GroupCart:
    group = await load_group(session, group_id, lock=True)
    await require_member(session, group, actor)
    require_organizer(group, actor)
    return group


async def checkout_quote(session: AsyncSession, group: GroupCart) -> groups.GroupQuote:
    result = await groups.quote(session, group, lock_profiles=True)
    if not result.lines:
        raise GuardrailError("EMPTY_CART", "Add at least one group item before checkout")
    if result.warnings:
        raise GuardrailError("GROUP_INVALID", " ".join(result.warnings))
    return result


@router.post("/{group_id}/preview")
async def preview_group(group_id: UUID, request: ReviewRequest, actor: Actor, session: Session):
    group = await authorized_checkout(session, group_id, actor)
    require_open(group, request.version)
    result = await checkout_quote(session, group)
    confirmation = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(seconds=settings.confirmation_ttl_seconds)
    group.checkout = {"primary": confirmation, "expires": expires.isoformat(), "state": result.state(group)}
    await session.commit()
    return {
        "confirmation_id": confirmation, "expires_at": expires, "version": group.version,
        "address": group.address, "totals": result.totals(),
        "items": [{"name": dish.name, "quantity": item.quantity, "owner": result.profiles[item.owner_id].name,
                   "line_total": commerce.rupees(dish.price_paise * item.quantity)} for item, dish in result.lines],
        "additional_confirmation_required": result.prices.total > commerce.HIGH_VALUE_THRESHOLD_PAISE,
    }


async def verify_preview(session: AsyncSession, group: GroupCart, confirmation: str) -> groups.GroupQuote:
    checkout = group.checkout
    if not checkout or checkout["primary"] != confirmation or datetime.fromisoformat(checkout["expires"]) <= datetime.now(UTC):
        raise GuardrailError("INVALID_CONFIRMATION", "The group preview changed or expired. Review the group again.")
    result = await checkout_quote(session, group)
    if result.state(group) != checkout["state"]:
        raise GuardrailError("GROUP_CHANGED", "The group quote changed. Review a fresh preview.")
    return result


@router.post("/{group_id}/approve-high-value")
async def approve_high_value(group_id: UUID, request: ApprovalRequest, actor: Actor, session: Session):
    group = await authorized_checkout(session, group_id, actor)
    require_open(group)
    result = await verify_preview(session, group, request.confirmation_id)
    if result.prices.total <= commerce.HIGH_VALUE_THRESHOLD_PAISE:
        raise GuardrailError("HIGH_VALUE_NOT_REQUIRED", "Additional confirmation only applies above ₹2,000")
    secondary = group.checkout.get("secondary") or secrets.token_urlsafe(32)
    group.checkout = {**group.checkout, "secondary": secondary}
    await session.commit()
    return {"confirmation_id": secondary}


@router.post("/{group_id}/confirm")
async def confirm_group(group_id: UUID, request: PlaceRequest, actor: Actor, session: Session):
    group = await authorized_checkout(session, group_id, actor)
    if group.order_id is not None and group.checkout.get("receipt") == request.model_dump(mode="json"):
        return order_result(await commerce.get_order(session, actor.id, group.order_id))
    require_open(group)
    result = await verify_preview(session, group, request.confirmation_id)
    if result.prices.total > commerce.HIGH_VALUE_THRESHOLD_PAISE and (
        not request.high_value_confirmation_id or group.checkout.get("secondary") != request.high_value_confirmation_id
    ):
        raise GuardrailError("HIGH_VALUE_CONFIRMATION_REQUIRED", "A second approval is required above ₹2,000")
    # Reserve a distinct internal order key. The group stores the client receipt.
    order = await commerce.record_simulated_order(
        session, actor.id, group.restaurant_id, result.prices, group.address, result.eta or 30,
        secrets.token_urlsafe(32), [(dish, item.quantity, dish.price_paise) for item, dish in result.lines],
    )
    group.order_id = order.id
    group.checkout = {"receipt": request.model_dump(mode="json"), "totals": result.totals()}
    group.version += 1
    await session.commit()
    return order_result(await commerce.get_order(session, actor.id, order.id))


@router.get("/{group_id}/order")
async def group_order(group_id: UUID, actor: Actor, session: Session):
    group = await load_group(session, group_id)
    await require_member(session, group, actor)
    if group.order_id is None:
        raise HTTPException(404, "No order has been placed")
    order = await session.get(Order, group.order_id)
    return order_result(order)
