"""Order lifecycle simulator and in-memory pub/sub (single-process)."""
import asyncio
import logging
from typing import Any

from sqlalchemy import select, update

from app.database import SessionLocal
from app.models import Order, utcnow

logger = logging.getLogger(__name__)

LIFECYCLE = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
TERMINAL_STATUSES = ("DELIVERED", "CANCELLED")
TRANSITION_DELAYS = [5.0, 8.0, 10.0, 12.0]

STATUS_MESSAGES = {
    "PLACED": "Your order has been placed.",
    "ACCEPTED": "The restaurant accepted your order.",
    "PREPARING": "Your food is being prepared.",
    "OUT_FOR_DELIVERY": "Your order is out for delivery.",
    "DELIVERED": "Your order has been delivered. Enjoy!",
    "CANCELLED": "Your order was cancelled.",
}

_subscribers: dict[str, set[asyncio.Queue]] = {}
_tasks: set[asyncio.Task] = set()


def build_event(order_id: str, status: str, updated_at) -> dict[str, Any]:
    return {
        "order_id": order_id,
        "status": status,
        "updated_at": updated_at.isoformat(),
        "message": STATUS_MESSAGES.get(status, status),
    }


def subscribe(order_id: str) -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue()
    _subscribers.setdefault(order_id, set()).add(queue)
    return queue


def unsubscribe(order_id: str, queue: asyncio.Queue) -> None:
    queues = _subscribers.get(order_id)
    if queues is not None:
        queues.discard(queue)
        if not queues:
            del _subscribers[order_id]


def publish(order_id: str, payload: dict[str, Any]) -> None:
    for queue in list(_subscribers.get(order_id, ())):
        queue.put_nowait(payload)


async def _advance(order_id: str) -> bool:
    """Move an order one step forward. Return False when the simulation should stop."""
    async with SessionLocal() as db:
        current = await db.scalar(select(Order.status).where(Order.id == order_id))
        if current is None or current in TERMINAL_STATUSES:
            return False
        next_status = LIFECYCLE[LIFECYCLE.index(current) + 1]
        now = utcnow()
        # Conditional update: a cancellation that lands first always wins.
        result = await db.execute(
            update(Order)
            .where(Order.id == order_id, Order.status == current)
            .values(status=next_status, updated_at=now)
        )
        await db.commit()
        if result.rowcount != 1:
            return False
    publish(order_id, build_event(order_id, next_status, now))
    return next_status != "DELIVERED"


async def _run(order_id: str) -> None:
    try:
        for delay in list(TRANSITION_DELAYS):
            await asyncio.sleep(delay)
            if not await _advance(order_id):
                return
    except Exception:
        logger.exception("Order simulation failed for %s", order_id)


def start_order_simulation(order_id: str) -> asyncio.Task:
    task = asyncio.create_task(_run(order_id), name=f"simulate-{order_id}")
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


def notify_order_cancelled(order_id: str) -> None:
    publish(order_id, build_event(order_id, "CANCELLED", utcnow()))
    for task in list(_tasks):
        if task.get_name() == f"simulate-{order_id}":
            task.cancel()


async def shutdown_simulator() -> None:
    tasks = list(_tasks)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    _tasks.clear()
    _subscribers.clear()
