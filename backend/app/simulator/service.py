import asyncio

from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import Order, OrderStatus, OrderStatusHistory

NEXT_STATUS = {
    OrderStatus.PLACED: OrderStatus.ACCEPTED,
    OrderStatus.ACCEPTED: OrderStatus.PREPARING,
    OrderStatus.PREPARING: OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.OUT_FOR_DELIVERY: OrderStatus.DELIVERED,
}


async def progress_orders_once() -> int:
    async with SessionLocal() as session:
        orders = (await session.execute(select(Order).where(Order.status.in_(list(NEXT_STATUS))).with_for_update(skip_locked=True))).scalars().all()
        for order in orders:
            order.status = NEXT_STATUS[order.status]
            session.add(OrderStatusHistory(order_id=order.id, status=order.status))
        await session.commit()
        return len(orders)


async def simulator_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.order_simulator_interval_seconds)
        except TimeoutError:
            await progress_orders_once()

