"""Shareable group carts. Friends add items; the host's safety rules still apply."""
import re
import secrets

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import GroupCart, User
from app.services import commerce
from app.services.guardrails import GuardrailViolationError, sanitize_untrusted_text

router = APIRouter(prefix="/api/group-cart", tags=["group orders"])

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
# Fields that would reveal where the host is.
_LOCATION_FIELDS = {"distance_km", "travel_minutes", "eta_minutes"}


class GroupItemRequest(BaseModel):
    participant_name: str = Field(min_length=1, max_length=40)
    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=10)

    @field_validator("participant_name")
    @classmethod
    def plain_name(cls, value: str) -> str:
        # This string reaches the host's AI agent, so it must be only a name.
        value = " ".join(value.split())
        if not re.fullmatch(r"[\w .'\-]+", value) or sanitize_untrusted_text(value)[1]:
            raise ValueError("Enter a plain name (letters, numbers, spaces, . ' -)")
        return value


def _public_dish(dish: dict) -> dict:
    return {key: value for key, value in dish.items() if key not in _LOCATION_FIELDS}


def _public_cart(cart: dict) -> dict:
    """Drop the host's address and budget from the shared view."""
    keys = ("restaurant", "items", "item_count", "subtotal", "total_amount")
    return {key: cart[key] for key in keys}


def _share_info(group: GroupCart) -> dict:
    return {
        "share_code": group.share_code,
        "share_url": f"{settings.FRONTEND_URL.rstrip('/')}/group/{group.share_code}",
        "is_active": group.is_active,
    }


async def _active_group(db: AsyncSession, share_code: str) -> tuple[GroupCart, User]:
    group = await db.get(GroupCart, share_code.strip().upper())
    host = await db.get(User, group.host_user_id) if group and group.is_active else None
    if host is None:
        raise GuardrailViolationError(
            code="GROUP_CART_NOT_FOUND",
            message="This group order link is invalid or has been closed.",
            status_code=404,
        )
    return group, host


@router.post("")
async def create_group_cart(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    group = await db.scalar(
        select(GroupCart)
        .where(GroupCart.host_user_id == user.id, GroupCart.is_active.is_(True))
        .limit(1)
    )
    if group is None:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        cart = await commerce.view_cart(db, user)
        group = GroupCart(
            share_code=code,
            host_user_id=user.id,
            restaurant_id=cart["restaurant"]["id"] if cart["restaurant"] else None,
        )
        db.add(group)
        await db.commit()
    return _share_info(group)


@router.get("/{share_code}")
async def read_group_cart(share_code: str, db: AsyncSession = Depends(get_db)) -> dict:
    group, host = await _active_group(db, share_code)
    cart = await commerce.view_cart(db, host)
    menu = None
    restaurants = []
    if cart["restaurant"]:
        full = await commerce.get_menu(db, host, cart["restaurant"]["id"], safe_only=True)
        menu = [_public_dish(dish) for dish in full["dishes"]]
    else:
        for entry in await commerce.search_restaurants(db, host, limit=20):
            public = _public_dish(entry)
            public["matching_dishes"] = [_public_dish(d) for d in entry["matching_dishes"]]
            restaurants.append(public)

    name_parts = host.name.split()
    return _share_info(group) | {
        "host_first_name": name_parts[0] if name_parts else "Host",
        "city": host.city,
        "safety_rules": {"diet": host.diet, "allergens": host.allergens},
        "cart": _public_cart(cart),
        "menu": menu,
        "open_restaurants": restaurants,
    }


@router.post("/{share_code}/items", status_code=status.HTTP_201_CREATED)
async def add_group_item(
    share_code: str, body: GroupItemRequest, db: AsyncSession = Depends(get_db)
) -> dict:
    group, host = await _active_group(db, share_code)
    cart = await commerce.add_to_cart(
        db, host, body.dish_id, body.quantity, added_by=body.participant_name
    )
    group.restaurant_id = cart["restaurant"]["id"]
    await db.commit()
    return _public_cart(cart)


@router.delete("/{share_code}")
async def close_group_cart(
    share_code: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    group, host = await _active_group(db, share_code)
    if host.id != user.id:
        raise GuardrailViolationError(
            code="GROUP_CART_NOT_FOUND",
            message="This group order link is invalid or has been closed.",
            status_code=404,
        )
    group.is_active = False
    await db.commit()
    return _share_info(group)
