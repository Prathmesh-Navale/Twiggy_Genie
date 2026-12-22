import secrets
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.database import get_session
from app.core.security import create_access_token, get_current_user, hash_password, verify_password
from app.guardrails import GuardrailService
from app.models import (
    Allergen,
    Cart,
    OrderConfirmation,
    User,
    UserAddress,
    UserAllergen,
    UserProfile,
)
from app.schemas import (
    EvalTokenRequest,
    LoginRequest,
    ProfileResponse,
    ProfileUpdate,
    SignupRequest,
    TokenResponse,
)
from app.services.commerce import lock_user

router = APIRouter(prefix="/api", tags=["authentication"])
eval_requests: dict[str, deque[datetime]] = defaultdict(deque)


async def ensure_allergens(session: AsyncSession, values: list[str]) -> list[Allergen]:
    names = GuardrailService.normalize_allergens(values)
    results = []
    for name in names:
        item = (await session.execute(select(Allergen).where(Allergen.name == name))).scalar_one_or_none()
        if item is None:
            item = Allergen(name=name)
            session.add(item)
            await session.flush()
        results.append(item)
    return results


async def create_user(session: AsyncSession, request: SignupRequest, *, evaluation: bool = False) -> User:
    if (await session.execute(select(User).where(func.lower(User.email) == request.email.lower()))).scalar_one_or_none():
        raise HTTPException(409, "Email already registered")
    user = User(email=request.email.lower(), password_hash=hash_password(request.password), is_evaluation=evaluation)
    session.add(user)
    await session.flush()
    profile = UserProfile(
        user_id=user.id, name=request.name, dietary_preference=request.diet, city=request.city,
        default_budget_paise=request.budget * 100 if request.budget is not None else None,
    )
    session.add(profile)
    session.add(UserAddress(user_id=user.id, address=request.address, city=request.city, latitude=request.latitude, longitude=request.longitude))
    for allergen in await ensure_allergens(session, request.allergens):
        session.add(UserAllergen(user_id=user.id, allergen_id=allergen.id))
    await session.commit()
    return user


@router.post("/auth/signup", response_model=TokenResponse, status_code=201)
async def signup(request: SignupRequest, session: AsyncSession = Depends(get_session)):
    user = await create_user(session, request)
    return TokenResponse(token=create_access_token(user.id))


@router.post("/auth/login", response_model=TokenResponse)
async def login(request: LoginRequest, session: AsyncSession = Depends(get_session)):
    user = (await session.execute(select(User).where(func.lower(User.email) == request.email.lower()))).scalar_one_or_none()
    if user is None or not verify_password(request.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    return TokenResponse(token=create_access_token(user.id, evaluation=user.is_evaluation))


@router.post("/eval/token", response_model=TokenResponse)
async def evaluation_token(request: EvalTokenRequest, http_request: Request, session: AsyncSession = Depends(get_session)):
    key = http_request.client.host if http_request.client else "unknown"
    now = datetime.now(UTC)
    bucket = eval_requests[key]
    while bucket and bucket[0] < now - timedelta(minutes=1):
        bucket.popleft()
    if len(bucket) >= settings.eval_rate_limit_per_minute:
        raise HTTPException(429, "Evaluation token rate limit exceeded")
    bucket.append(now)
    suffix = secrets.token_hex(8)
    signup_request = SignupRequest(
        name="Evaluation User", email=f"eval-{suffix}@twiggygenie.com", password=secrets.token_urlsafe(24),
        city=request.city, diet=request.diet, allergens=request.allergens,
        address=f"Evaluation address, {request.city}", budget=request.budget,
    )
    user = await create_user(session, signup_request, evaluation=True)
    return TokenResponse(token=create_access_token(user.id, evaluation=True))


async def profile_response(session: AsyncSession, user: User) -> ProfileResponse:
    profile = (await session.execute(select(UserProfile).where(UserProfile.user_id == user.id).options(selectinload(UserProfile.allergens).joinedload(UserAllergen.allergen), selectinload(UserProfile.addresses)))).scalar_one()
    address = next((x for x in profile.addresses if x.is_default), None)
    return ProfileResponse(
        id=user.id, email=user.email, name=profile.name, city=profile.city, diet=profile.dietary_preference,
        allergens=[x.allergen.name for x in profile.allergens], prefer_spicy=profile.prefer_spicy,
        budget=profile.default_budget_paise // 100 if profile.default_budget_paise is not None else None,
        address={"id": str(address.id), "address": address.address, "city": address.city, "latitude": float(address.latitude) if address and address.latitude is not None else None, "longitude": float(address.longitude) if address and address.longitude is not None else None} if address else None,
    )


@router.get("/auth/me", response_model=ProfileResponse)
async def me(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await profile_response(session, user)


@router.patch("/auth/me", response_model=ProfileResponse)
async def update_profile(request: ProfileUpdate, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    await lock_user(session, user.id)
    profile = (await session.execute(select(UserProfile).where(UserProfile.user_id == user.id).options(selectinload(UserProfile.addresses)))).scalar_one()
    changes = request.model_dump(exclude_unset=True)
    if any(changes.get(key, True) is None for key in ("name", "city", "address")):
        raise HTTPException(422, "Name, city and address cannot be null")
    if "name" in changes:
        profile.name = changes["name"]
    if "city" in changes:
        profile.city = changes["city"]
    if "diet" in changes:
        profile.dietary_preference = changes["diet"] or "nonveg"
    if "budget" in changes:
        profile.default_budget_paise = changes["budget"] * 100 if changes["budget"] is not None else None
    if "allergens" in changes:
        await session.execute(delete(UserAllergen).where(UserAllergen.user_id == user.id))
        for allergen in await ensure_allergens(session, changes["allergens"] or []):
            session.add(UserAllergen(user_id=user.id, allergen_id=allergen.id))
    if "prefer_spicy" in changes:
        profile.prefer_spicy = changes["prefer_spicy"]
    address = next((x for x in profile.addresses if x.is_default), None)
    if any(k in changes for k in ("address", "latitude", "longitude", "city")):
        if address is None:
            address = UserAddress(user_id=user.id, address=changes.get("address", f"Address, {profile.city}"), city=profile.city)
            session.add(address)
        if "address" in changes:
            address.address = changes["address"]
        address.city = profile.city
        if "latitude" in changes:
            address.latitude = changes["latitude"]
        if "longitude" in changes:
            address.longitude = changes["longitude"]
    profile.preference_version += 1
    cart_ids = select(Cart.id).where(Cart.user_id == user.id, Cart.status == "ACTIVE")
    await session.execute(delete(OrderConfirmation).where(OrderConfirmation.cart_id.in_(cart_ids), OrderConfirmation.used_at.is_(None)))
    await session.commit()
    return await profile_response(session, user)

