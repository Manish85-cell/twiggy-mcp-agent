"""REST endpoints for discovery, cart and orders."""
import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import decode_user_id_from_token, get_current_user
from app.database import SessionLocal, get_db
from app.models import User
from app.services import commerce, simulator

router = APIRouter(prefix="/api", tags=["commerce"])

HEARTBEAT_SECONDS = 15.0
MAX_STREAM_SECONDS = 600.0

_optional_bearer = HTTPBearer(auto_error=False)


class AddItemRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=-50, le=50)
    replace_cart: bool = False


class UpdateItemRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(max_length=64)
    confirm_high_value: bool = False


@router.get("/restaurants")
async def list_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = Query(default=None, max_length=100),
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: int | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta: int | None = Query(default=None, ge=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    include_closed: bool = False,
    limit: int = Query(default=10, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    return await commerce.search_restaurants(
        db, user, city, cuisine, query, veg_only, jain_only, max_price,
        min_rating, max_eta, min_spice, max_spice, include_closed, limit,
    )


@router.get("/restaurants/{restaurant_id}/menu")
async def menu(
    restaurant_id: str,
    safe_only: bool = False,
    max_price: int | None = Query(default=None, ge=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    query: str | None = Query(default=None, max_length=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await commerce.get_menu(
        db, user, restaurant_id, safe_only, max_price, min_spice, max_spice, query
    )


@router.get("/cart")
async def get_cart(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    return await commerce.view_cart(db, user)


@router.post("/cart/items")
async def add_item(
    body: AddItemRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await commerce.add_to_cart(db, user, body.dish_id, body.quantity, body.replace_cart)


@router.patch("/cart/items/{dish_id}")
async def patch_item(
    dish_id: str,
    body: UpdateItemRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await commerce.update_cart_item(db, user, dish_id, body.quantity)


@router.delete("/cart")
async def delete_cart(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    return await commerce.clear_cart(db, user)


@router.post("/orders/preview")
async def preview(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    return await commerce.preview_order(db, user)


@router.post("/orders", status_code=status.HTTP_201_CREATED)
async def place(
    body: PlaceOrderRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await commerce.place_order(db, user, body.confirmation_id, body.confirm_high_value)


@router.get("/orders")
async def orders(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> list[dict]:
    return await commerce.list_orders(db, user)


@router.get("/orders/preferences")
async def preferences(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    return await commerce.get_user_order_preferences(db, user)


@router.get("/orders/{order_id}")
async def order_detail(
    order_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await commerce.track_order(db, user, order_id)


@router.post("/orders/{order_id}/cancel")
async def cancel(
    order_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await commerce.cancel_order(db, user, order_id)


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


async def _current_event(user_id: str, order_id: str) -> dict:
    """Read status with a short-lived session so streams never pin a connection."""
    async with SessionLocal() as db:
        user = await db.get(User, user_id)
        if user is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing token")
        order = await commerce.track_order(db, user, order_id)
    return {
        "order_id": order["id"],
        "status": order["status"],
        "updated_at": order["updated_at"],
        "message": order["status_message"],
    }


@router.get("/orders/{order_id}/events")
async def order_events(
    order_id: str,
    token: str | None = None,
    credentials: HTTPAuthorizationCredentials | None = Depends(_optional_bearer),
) -> StreamingResponse:
    raw_token = credentials.credentials if credentials else token
    user_id = decode_user_id_from_token(raw_token) if raw_token else None
    if not user_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing token")

    order_id = order_id.strip().upper()
    await _current_event(user_id, order_id)  # ownership check before streaming

    async def stream() -> AsyncIterator[str]:
        # Subscribe before reading the snapshot so no transition can be missed.
        queue = simulator.subscribe(order_id)
        try:
            event = await _current_event(user_id, order_id)
            yield _sse(event)
            last = event["status"]
            loop = asyncio.get_running_loop()
            deadline = loop.time() + MAX_STREAM_SECONDS
            while last not in simulator.TERMINAL_STATUSES and loop.time() < deadline:
                try:
                    event = await asyncio.wait_for(queue.get(), HEARTBEAT_SECONDS)
                except TimeoutError:
                    event = await _current_event(user_id, order_id)
                    if event["status"] == last:
                        yield ": keep-alive\n\n"
                        continue
                status_now = event["status"]
                stale = status_now != "CANCELLED" and (
                    simulator.LIFECYCLE.index(status_now) <= simulator.LIFECYCLE.index(last)
                )
                if stale:
                    continue
                yield _sse(event)
                last = status_now
        finally:
            simulator.unsubscribe(order_id, queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
