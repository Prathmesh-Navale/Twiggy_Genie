import asyncio
import json
from datetime import UTC
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import SessionLocal, get_session
from app.core.security import get_current_user
from app.models import Order, User
from app.schemas import (
    CartAddRequest,
    CartResult,
    CartUpdateRequest,
    OrderResult,
    PlaceOrderRequest,
    PreviewResult,
    RestaurantResult,
    SearchFilters,
)
from app.services import commerce

router = APIRouter(prefix="/api", tags=["commerce"])


def order_result(order: Order) -> OrderResult:
    def utc(value):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value

    return OrderResult(
        id=order.id, status=order.status, total=commerce.rupees(order.total_paise),
        estimated_delivery_at=utc(order.estimated_delivery_at), created_at=utc(order.created_at),
        history=[{"status": item.status.value, "changed_at": utc(item.changed_at)} for item in sorted(order.history, key=lambda x: x.changed_at)],
    )


@router.get("/restaurants", response_model=list[RestaurantResult])
async def restaurants(
    text: str | None = None, city: str | None = None, cuisine: str | None = None,
    dietary_preference: str | None = None, allergens: list[str] = Query(default=[]),
    min_price: int | None = None, max_price: int | None = None, min_rating: float | None = None,
    spice_level: int | None = None, max_eta_minutes: int | None = None, available_only: bool = True,
    limit: int = 10, offset: int = 0, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
):
    filters = SearchFilters(**{k: v for k, v in locals().items() if k in SearchFilters.model_fields})
    return await commerce.search_restaurants(session, user.id, filters)


@router.get("/restaurants/{restaurant_id}/menu")
async def menu(restaurant_id: str, max_price: int | None = None, spice_level: int | None = None, allergens: list[str] = Query(default=[]), user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await commerce.get_menu(session, user.id, restaurant_id, SearchFilters(max_price=max_price, spice_level=spice_level, allergens=allergens))


@router.get("/cart", response_model=CartResult)
async def view_cart(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await commerce.view_cart(session, user.id)


@router.post("/cart/items", response_model=CartResult)
async def add_item(request: CartAddRequest, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await commerce.mutate_cart(session, user.id, request.dish_id, request.quantity, hard_budget_paise=request.hard_budget * 100 if request.hard_budget is not None else None, request_allergens=request.request_allergens, dietary_preference=request.dietary_preference, max_eta_minutes=request.max_eta_minutes)


@router.patch("/cart/items/{dish_id}", response_model=CartResult)
async def update_item(dish_id: str, request: CartUpdateRequest, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await commerce.update_cart_item(session, user.id, dish_id, request.quantity)


@router.delete("/cart/items/{dish_id}", response_model=CartResult)
async def remove_item(dish_id: str, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await commerce.remove_cart_item(session, user.id, dish_id)


@router.delete("/cart", response_model=CartResult)
async def empty_cart(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await commerce.clear_cart(session, user.id)


@router.post("/orders/preview", response_model=PreviewResult)
async def preview(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await commerce.preview_order(session, user.id)


@router.post("/orders/confirm-high-value")
async def high_value_confirmation(confirmation_id: str, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    result = await commerce.create_high_value_confirmation(session, user.id, confirmation_id)
    return {"confirmation_id": result.id, "expires_at": result.expires_at}


@router.post("/orders", response_model=OrderResult)
async def create_order(request: PlaceOrderRequest, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return order_result(await commerce.place_order(session, user.id, request.confirmation_id, request.idempotency_key, request.high_value_confirmation_id))


@router.get("/orders", response_model=list[OrderResult])
async def history(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    orders = (await session.execute(select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc()).options(selectinload(Order.history)))).scalars().unique().all()
    return [order_result(order) for order in orders]


@router.get("/orders/{order_id}", response_model=OrderResult)
async def track(order_id: UUID, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return order_result(await commerce.get_order(session, user.id, order_id))


@router.post("/orders/{order_id}/cancel", response_model=OrderResult)
async def cancel(order_id: UUID, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return order_result(await commerce.cancel_order(session, user.id, order_id))


@router.get("/orders/{order_id}/events")
async def order_events(
    order_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
):
    async with SessionLocal() as event_session:
        await commerce.get_order(event_session, user.id, order_id)

    async def stream():
        last_status = None
        while not await request.is_disconnected():
            async with SessionLocal() as event_session:
                order = await commerce.get_order(event_session, user.id, order_id)
                if order.status.value != last_status:
                    last_status = order.status.value
                    payload = order_result(order).model_dump(mode="json")
                    yield f"event: order-status\ndata: {json.dumps(payload)}\n\n"
                if order.status.value in {"DELIVERED", "CANCELLED"}:
                    break
            await asyncio.sleep(2)
        yield "event: close\ndata: {}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

