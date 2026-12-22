import asyncio

from sqlalchemy import select, update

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
        count = 0
        for order in orders:
            next_status = NEXT_STATUS[order.status]
            result = await session.execute(
                update(Order).where(Order.id == order.id, Order.status == order.status)
                .values(status=next_status).returning(Order.id)
            )
            if result.scalar_one_or_none() is not None:
                session.add(OrderStatusHistory(order_id=order.id, status=next_status))
                count += 1
        await session.commit()
        return count


async def simulator_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.order_simulator_interval_seconds)
        except TimeoutError:
            await progress_orders_once()

