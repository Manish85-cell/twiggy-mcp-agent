"""Commerce domain logic. Every REST route and MCP tool must go through here.

Cart locks and the order simulator live in memory, so run a single worker process.
"""
import asyncio
import hashlib
import json
import math
import uuid
import weakref
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import normalize_city
from app.models import (
    Cart,
    CartItem,
    Dish,
    GroupCart,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    utcnow,
)
from app.services import simulator
from app.services.guardrails import (
    HIGH_VALUE_THRESHOLD,
    GuardrailViolationError,
    check_allergen_safety,
    check_diet_safety,
    check_restaurant_open,
    is_dish_safe,
    sanitize_untrusted_text,
)

MAX_ITEM_QUANTITY = 50
CONFIRMATION_TTL = timedelta(minutes=5)
CANCELLABLE_STATUSES = ("PLACED", "ACCEPTED")

_locks: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


def _user_lock(user_id: str) -> asyncio.Lock:
    lock = _locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _locks[user_id] = lock
    return lock


def _not_found(code: str, message: str) -> GuardrailViolationError:
    return GuardrailViolationError(code=code, message=message, status_code=404)


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


# ---------------------------------------------------------------- distance and ETA


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(a))


def _travel(user: User, restaurant: Restaurant) -> tuple[float, int]:
    distance = haversine_km(user.lat, user.lng, restaurant.lat, restaurant.lng)
    return round(distance, 2), max(5, round(distance * 2.5))


# ---------------------------------------------------------------- serialisers


def _restaurant_summary(restaurant: Restaurant) -> dict:
    about, sanitized = sanitize_untrusted_text(restaurant.description)
    return {
        "id": restaurant.id,
        "name": restaurant.name,
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        "about": about,
        "untrusted_data_sanitized": sanitized,
        "rating": restaurant.rating,
        "open_hours": restaurant.open_hours,
        "is_open": restaurant.is_open,
        "price_band": restaurant.price_band,
    }


def _dish_summary(dish: Dish, travel_minutes: int) -> dict:
    return {
        "id": dish.id,
        "name": dish.name,
        "price": dish.price,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": list(dish.allergens),
        "prep_minutes": dish.prep_minutes,
        "eta_minutes": dish.prep_minutes + travel_minutes,
        "rating": dish.rating,
    }


def _spice_ok(dish: Dish, min_spice: int | None, max_spice: int | None) -> bool:
    return (min_spice is None or dish.spice_level >= min_spice) and (
        max_spice is None or dish.spice_level <= max_spice
    )


# ---------------------------------------------------------------- discovery


async def search_restaurants(
    db: AsyncSession,
    user: User,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    include_closed: bool = False,
    limit: int = 10,
) -> list[dict]:
    target_city = city or user.city
    try:
        target_city = normalize_city(target_city)
    except ValueError:
        return []

    statement = select(Restaurant).where(Restaurant.city == target_city)
    if not include_closed:
        statement = statement.where(Restaurant.is_open.is_(True))
    if min_rating is not None:
        statement = statement.where(Restaurant.rating >= min_rating)
    restaurants = list(await db.scalars(statement))
    if cuisine:
        wanted = cuisine.strip().lower()
        restaurants = [r for r in restaurants if wanted in r.cuisine.lower()]
    if not restaurants:
        return []

    dishes_by_restaurant: dict[str, list[Dish]] = {}
    for dish in await db.scalars(
        select(Dish).where(Dish.restaurant_id.in_([r.id for r in restaurants]))
    ):
        dishes_by_restaurant.setdefault(dish.restaurant_id, []).append(dish)

    needle = " ".join((query or "").split()).lower()
    ranked: list[tuple[tuple, dict]] = []
    for restaurant in restaurants:
        distance_km, travel_minutes = _travel(user, restaurant)
        place_matches = bool(needle) and (
            needle in restaurant.name.lower() or needle in restaurant.cuisine.lower()
        )
        matches = [
            dish
            for dish in dishes_by_restaurant.get(restaurant.id, [])
            if is_dish_safe(user, dish)[0]
            and (not veg_only or dish.veg_type == "veg")
            and (not jain_only or (dish.veg_type == "veg" and dish.jain_friendly))
            and (max_price is None or dish.price <= max_price)
            and _spice_ok(dish, min_spice, max_spice)
            and (max_eta is None or dish.prep_minutes + travel_minutes <= max_eta)
            and (not needle or place_matches or needle in dish.name.lower())
        ]
        if not matches:
            continue
        matches.sort(
            key=lambda d: (not (needle and needle in d.name.lower()), -d.rating, d.price, d.id)
        )
        eta = min(d.prep_minutes for d in matches) + travel_minutes
        payload = _restaurant_summary(restaurant) | {
            "distance_km": distance_km,
            "travel_minutes": travel_minutes,
            "eta_minutes": eta,
            "matching_dishes": [_dish_summary(d, travel_minutes) for d in matches[:5]],
        }
        rank = (
            not restaurant.is_open,
            restaurant.name.lower() != needle,
            -restaurant.rating,
            eta,
            restaurant.id,
        )
        ranked.append((rank, payload))

    ranked.sort(key=lambda entry: entry[0])
    return [payload for _, payload in ranked[: max(1, min(limit, 50))]]


async def _get_restaurant(db: AsyncSession, restaurant_id: str) -> Restaurant:
    restaurant = await db.get(Restaurant, restaurant_id.strip().upper(), populate_existing=True)
    if restaurant is None:
        raise _not_found("RESTAURANT_NOT_FOUND", f"Restaurant '{restaurant_id}' was not found.")
    return restaurant


async def _get_dish(db: AsyncSession, dish_id: str) -> Dish:
    dish = await db.get(Dish, dish_id.strip().upper(), populate_existing=True)
    if dish is None:
        raise _not_found("DISH_NOT_FOUND", f"Dish '{dish_id}' was not found.")
    return dish


async def get_menu(
    db: AsyncSession,
    user: User,
    restaurant_id: str,
    safe_only: bool = False,
    max_price: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    query: str | None = None,
) -> dict:
    restaurant = await _get_restaurant(db, restaurant_id)
    distance_km, travel_minutes = _travel(user, restaurant)
    needle = " ".join((query or "").split()).lower()

    dishes = []
    for dish in await db.scalars(
        select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id)
    ):
        safe, warnings = is_dish_safe(user, dish)
        if (
            (safe_only and not safe)
            or (max_price is not None and dish.price > max_price)
            or not _spice_ok(dish, min_spice, max_spice)
            or (needle and needle not in dish.name.lower())
        ):
            continue
        dishes.append(
            _dish_summary(dish, travel_minutes)
            | {"is_safe_for_user": safe, "safety_warnings": warnings}
        )

    return {
        "restaurant": _restaurant_summary(restaurant),
        "distance_km": distance_km,
        "travel_minutes": travel_minutes,
        "dishes": dishes,
    }


# ---------------------------------------------------------------- cart


async def _get_cart(db: AsyncSession, user_id: str) -> Cart | None:
    return await db.scalar(
        select(Cart).where(Cart.user_id == user_id).execution_options(populate_existing=True)
    )


async def _cart_lines(db: AsyncSession, cart: Cart | None) -> list[tuple[CartItem, Dish]]:
    if cart is None:
        return []
    result = await db.execute(
        select(CartItem, Dish)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.cart_id == cart.id)
        .order_by(CartItem.id)
        .execution_options(populate_existing=True)
    )
    return [(item, dish) for item, dish in result.all()]


def compute_cart_hash(restaurant_id: str, items: list) -> str:
    """Hash cart contents. Items are CartItem rows or dicts with dish_id and quantity."""
    totals: Counter[str] = Counter()
    for item in items:
        if isinstance(item, dict):
            totals[item["dish_id"]] += item["quantity"]
        else:
            totals[item.dish_id] += item.quantity
    canonical = json.dumps([restaurant_id, sorted(totals.items())], separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


async def view_cart(db: AsyncSession, user: User) -> dict:
    cart = await _get_cart(db, user.id)
    lines = await _cart_lines(db, cart)
    restaurant = None
    eta = None
    if lines:
        row = await _get_restaurant(db, cart.restaurant_id)
        restaurant = _restaurant_summary(row)
        eta = max(dish.prep_minutes for _, dish in lines) + _travel(user, row)[1]

    items = [
        {
            "dish_id": dish.id,
            "name": dish.name,
            "unit_price": dish.price,
            "quantity": item.quantity,
            "line_total": dish.price * item.quantity,
            "spice_level": dish.spice_level,
            "veg_type": dish.veg_type,
            "jain_friendly": dish.jain_friendly,
            "allergens": list(dish.allergens),
            "added_by": item.added_by,
        }
        for item, dish in lines
    ]
    subtotal = sum(entry["line_total"] for entry in items)
    total = subtotal  # prices include GST and delivery is free
    return {
        "restaurant": restaurant,
        "items": items,
        "item_count": sum(entry["quantity"] for entry in items),
        "subtotal": subtotal,
        "delivery_fee": 0,
        "taxes": 0,
        "total_amount": total,
        "eta_minutes": eta,
        "delivery_address": user.address,
        "default_budget": user.default_budget,
        "exceeds_budget": total > user.default_budget,
        "requires_high_value_reconfirmation": total > HIGH_VALUE_THRESHOLD,
    }


def _check_line_limit(quantity: int) -> None:
    if quantity > MAX_ITEM_QUANTITY:
        raise GuardrailViolationError(
            code="INVALID_QUANTITY",
            message=f"You can order at most {MAX_ITEM_QUANTITY} of one dish.",
            details={"requested": quantity, "max": MAX_ITEM_QUANTITY},
        )


def _check_dish_allowed(user: User, restaurant: Restaurant, dish: Dish) -> None:
    check_restaurant_open(restaurant)
    check_diet_safety(user.diet, dish)
    check_allergen_safety(user.allergens, dish)


async def add_to_cart(
    db: AsyncSession,
    user: User,
    dish_id: str,
    quantity: int = 1,
    replace_cart: bool = False,
    added_by: str | None = None,
) -> dict:
    """Add (or with a negative quantity, reduce) a dish. Returns the cart."""
    if quantity == 0:
        raise GuardrailViolationError(code="INVALID_QUANTITY", message="Quantity cannot be zero.")

    async with _user_lock(user.id):
        dish = await _get_dish(db, dish_id)
        restaurant = await _get_restaurant(db, dish.restaurant_id)
        if quantity > 0:
            _check_dish_allowed(user, restaurant, dish)

        cart = await _get_cart(db, user.id)
        lines = await _cart_lines(db, cart)
        replacing = False
        if lines and cart.restaurant_id != restaurant.id:
            if quantity > 0 and not replace_cart:
                raise GuardrailViolationError(
                    code="DIFFERENT_RESTAURANT_IN_CART",
                    message=(
                        "Your cart has items from another restaurant. "
                        "Set replace_cart=true to clear it and add this dish."
                    ),
                    details={
                        "cart_restaurant_id": cart.restaurant_id,
                        "new_restaurant_id": restaurant.id,
                    },
                )
            replacing = quantity > 0

        existing = next(
            (
                item
                for item, _ in lines
                if not replacing and item.dish_id == dish.id and item.added_by == added_by
            ),
            None,
        )
        if quantity < 0 and existing is None:
            raise _not_found("ITEM_NOT_IN_CART", f"'{dish.name}' is not in your cart.")

        other_quantity = sum(
            item.quantity for item, _ in lines if not replacing and item.dish_id == dish.id
        )
        _check_line_limit(other_quantity + quantity)

        # All checks passed; only now change anything.
        if cart is None:
            cart = Cart(user_id=user.id)
            db.add(cart)
            await db.flush()
        if replacing:
            for item, _ in lines:
                await db.delete(item)
            lines = []

        if existing is None:
            db.add(
                CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity, added_by=added_by)
            )
        else:
            existing.quantity += quantity
            if existing.quantity <= 0:
                await db.delete(existing)

        await db.flush()
        cart.restaurant_id = restaurant.id if await _cart_lines(db, cart) else None
        cart.updated_at = utcnow()
        await db.commit()
        return await view_cart(db, user)


async def update_cart_item(db: AsyncSession, user: User, dish_id: str, quantity: int) -> dict:
    """Set the total quantity of a dish across everyone who added it."""
    async with _user_lock(user.id):
        dish = await _get_dish(db, dish_id)
        cart = await _get_cart(db, user.id)
        lines = await _cart_lines(db, cart)
        mine = [item for item, _ in lines if item.dish_id == dish.id]
        if not mine:
            raise _not_found("ITEM_NOT_IN_CART", f"'{dish.name}' is not in your cart.")

        target = max(0, quantity)
        delta = target - sum(item.quantity for item in mine)
        if delta > 0:
            _check_line_limit(target)
            restaurant = await _get_restaurant(db, dish.restaurant_id)
            _check_dish_allowed(user, restaurant, dish)
            host_line = next((item for item in mine if item.added_by is None), None)
            if host_line is None:
                db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=delta))
            else:
                host_line.quantity += delta
        elif delta < 0:
            remaining = -delta
            # Reduce the host's own line first, then the most recent additions.
            for item in sorted(mine, key=lambda i: (i.added_by is not None, -i.id)):
                taken = min(item.quantity, remaining)
                item.quantity -= taken
                remaining -= taken
                if item.quantity == 0:
                    await db.delete(item)
                if remaining == 0:
                    break

        await db.flush()
        if not await _cart_lines(db, cart):
            cart.restaurant_id = None
        cart.updated_at = utcnow()
        await db.commit()
        return await view_cart(db, user)


async def _empty_cart(db: AsyncSession, cart: Cart | None) -> None:
    if cart is None:
        return
    for item, _ in await _cart_lines(db, cart):
        await db.delete(item)
    cart.restaurant_id = None
    cart.updated_at = utcnow()


async def clear_cart(db: AsyncSession, user: User) -> dict:
    async with _user_lock(user.id):
        await _empty_cart(db, await _get_cart(db, user.id))
        await db.commit()
        return await view_cart(db, user)


# ---------------------------------------------------------------- ordering


async def _validated_cart(
    db: AsyncSession, user: User
) -> tuple[Cart, Restaurant, list[tuple[CartItem, Dish]]]:
    cart = await _get_cart(db, user.id)
    lines = await _cart_lines(db, cart)
    if not lines:
        raise GuardrailViolationError(code="EMPTY_CART", message="Your cart is empty.")
    restaurant = await _get_restaurant(db, cart.restaurant_id)
    check_restaurant_open(restaurant)
    for _, dish in lines:
        check_diet_safety(user.diet, dish)
        check_allergen_safety(user.allergens, dish)
    return cart, restaurant, lines


async def preview_order(db: AsyncSession, user: User) -> dict:
    async with _user_lock(user.id):
        _, restaurant, lines = await _validated_cart(db, user)
        summary = await view_cart(db, user)
        total = summary["total_amount"]
        confirmation = OrderConfirmation(
            id=str(uuid.uuid4()),
            user_id=user.id,
            restaurant_id=restaurant.id,
            cart_hash=compute_cart_hash(restaurant.id, [item for item, _ in lines]),
            total_amount=total,
            requires_high_value_confirm=total > HIGH_VALUE_THRESHOLD,
            expires_at=utcnow() + CONFIRMATION_TTL,
            used=False,
        )
        db.add(confirmation)
        await db.commit()

    warnings = []
    if total > HIGH_VALUE_THRESHOLD:
        warnings.append(
            f"High-value order: ₹{total} is above ₹{HIGH_VALUE_THRESHOLD}. "
            "Please explicitly re-confirm before placing it."
        )
    if total > user.default_budget:
        warnings.append(f"Total ₹{total} is over your budget of ₹{user.default_budget}.")

    return summary | {
        "confirmation_id": confirmation.id,
        "expires_at": confirmation.expires_at.isoformat(),
        "warning_message": " ".join(warnings) or None,
    }


def _invalid_confirmation() -> GuardrailViolationError:
    return GuardrailViolationError(
        code="INVALID_CONFIRMATION_ID",
        message="Invalid confirmation_id. Preview the order first and use the id it returns.",
    )


def _used_confirmation() -> GuardrailViolationError:
    return GuardrailViolationError(
        code="CONFIRMATION_ALREADY_USED",
        message="This confirmation has already been used. Preview the order again.",
    )


async def place_order(
    db: AsyncSession, user: User, confirmation_id: str, confirm_high_value: bool = False
) -> dict:
    async with _user_lock(user.id):
        confirmation = None
        if confirmation_id:
            confirmation = await db.get(
                OrderConfirmation, confirmation_id, populate_existing=True
            )
        if confirmation is None or confirmation.user_id != user.id:
            raise _invalid_confirmation()
        if confirmation.used:
            raise _used_confirmation()
        if _aware(confirmation.expires_at) <= utcnow():
            raise GuardrailViolationError(
                code="CONFIRMATION_EXPIRED",
                message="This confirmation has expired. Preview the order again.",
            )

        cart = await _get_cart(db, user.id)
        lines = await _cart_lines(db, cart)
        total = sum(dish.price * item.quantity for item, dish in lines)
        if (
            not lines
            or compute_cart_hash(cart.restaurant_id, [item for item, _ in lines])
            != confirmation.cart_hash
            or total != confirmation.total_amount
        ):
            raise GuardrailViolationError(
                code="CART_MODIFIED_SINCE_PREVIEW",
                message="Your cart changed after the preview. Preview the order again.",
            )

        cart, restaurant, lines = await _validated_cart(db, user)

        if total > HIGH_VALUE_THRESHOLD and not confirm_high_value:
            raise GuardrailViolationError(
                code="HIGH_VALUE_RECONFIRM_REQUIRED",
                message=(
                    f"Order total ₹{total} exceeds ₹{HIGH_VALUE_THRESHOLD}. "
                    "Explicit re-confirmation is required (confirm_high_value=true)."
                ),
                details={"total_amount": total, "threshold": HIGH_VALUE_THRESHOLD},
            )

        # Claim the confirmation atomically so it can never create two orders.
        claimed = await db.execute(
            update(OrderConfirmation)
            .where(OrderConfirmation.id == confirmation.id, OrderConfirmation.used.is_(False))
            .values(used=True)
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            raise _used_confirmation()
        # Retire any other outstanding previews for this user.
        await db.execute(
            update(OrderConfirmation)
            .where(OrderConfirmation.user_id == user.id, OrderConfirmation.used.is_(False))
            .values(used=True)
            .execution_options(synchronize_session=False)
        )

        order = Order(
            id=f"ORD-{uuid.uuid4().hex[:8].upper()}",
            user_id=user.id,
            restaurant_id=restaurant.id,
            status="PLACED",
            subtotal=total,
            delivery_fee=0,
            taxes=0,
            total_amount=total,
            delivery_address=user.address,
            eta_minutes=max(d.prep_minutes for _, d in lines) + _travel(user, restaurant)[1],
            confirmation_id=confirmation.id,
        )
        db.add(order)
        await db.flush()
        for item, dish in lines:
            db.add(
                OrderItem(
                    order_id=order.id,
                    dish_id=dish.id,
                    dish_name=dish.name,
                    unit_price=dish.price,
                    quantity=item.quantity,
                    added_by=item.added_by,
                )
            )
        await _empty_cart(db, cart)
        # A share link is only good for one order.
        await db.execute(
            update(GroupCart)
            .where(GroupCart.host_user_id == user.id, GroupCart.is_active.is_(True))
            .values(is_active=False)
        )
        await db.commit()

    simulator.start_order_simulation(order.id)
    return await _order_payload(db, order)


# ---------------------------------------------------------------- order history


async def _order_payload(db: AsyncSession, order: Order) -> dict:
    restaurant = await _get_restaurant(db, order.restaurant_id)
    items = await db.scalars(
        select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.id)
    )
    reached = (
        simulator.LIFECYCLE.index(order.status) if order.status in simulator.LIFECYCLE else -1
    )
    return {
        "id": order.id,
        "status": order.status,
        "status_message": simulator.STATUS_MESSAGES.get(order.status, order.status),
        "timeline": [
            {"status": status, "completed": index <= reached}
            for index, status in enumerate(simulator.LIFECYCLE)
        ],
        "restaurant": _restaurant_summary(restaurant),
        "items": [
            {
                "dish_id": item.dish_id,
                "name": item.dish_name,
                "unit_price": item.unit_price,
                "quantity": item.quantity,
                "line_total": item.unit_price * item.quantity,
                "added_by": item.added_by,
            }
            for item in items
        ],
        "subtotal": order.subtotal,
        "delivery_fee": order.delivery_fee,
        "taxes": order.taxes,
        "total_amount": order.total_amount,
        "eta_minutes": order.eta_minutes,
        "delivery_address": order.delivery_address,
        "created_at": _aware(order.created_at).isoformat(),
        "updated_at": _aware(order.updated_at).isoformat(),
    }


async def _owned_order(db: AsyncSession, user: User, order_id: str) -> Order:
    order = await db.get(Order, order_id.strip().upper(), populate_existing=True)
    # Same answer for "missing" and "someone else's", so ids cannot be probed.
    if order is None or order.user_id != user.id:
        raise _not_found("ORDER_NOT_FOUND", f"Order '{order_id}' was not found.")
    return order


async def list_orders(db: AsyncSession, user: User) -> list[dict]:
    orders = list(
        await db.scalars(
            select(Order)
            .where(Order.user_id == user.id)
            .order_by(Order.created_at.desc())
            .execution_options(populate_existing=True)
        )
    )
    return [await _order_payload(db, order) for order in orders]


async def track_order(db: AsyncSession, user: User, order_id: str) -> dict:
    return await _order_payload(db, await _owned_order(db, user, order_id))


async def cancel_order(db: AsyncSession, user: User, order_id: str) -> dict:
    order = await _owned_order(db, user, order_id)
    result = await db.execute(
        update(Order)
        .where(Order.id == order.id, Order.status.in_(CANCELLABLE_STATUSES))
        .values(status="CANCELLED", updated_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    await db.refresh(order)
    if result.rowcount != 1:
        raise GuardrailViolationError(
            code="ORDER_NOT_CANCELLABLE",
            message=f"Order {order.id} is {order.status} and can no longer be cancelled.",
            details={"order_id": order.id, "status": order.status},
        )
    simulator.notify_order_cancelled(order.id)
    return await _order_payload(db, order)


async def get_user_order_preferences(db: AsyncSession, user: User) -> dict:
    orders = list(
        await db.scalars(
            select(Order)
            .where(Order.user_id == user.id, Order.status != "CANCELLED")
            .order_by(Order.created_at.desc())
        )
    )
    if not orders:
        return {
            "total_orders": 0,
            "favorite_restaurants": [],
            "frequent_dishes": [],
            "usual_summary": "No past orders yet.",
        }

    visits = Counter(order.restaurant_id for order in orders)
    names = {
        r.id: r.name
        for r in await db.scalars(select(Restaurant).where(Restaurant.id.in_(list(visits))))
    }
    favorites = [
        {"restaurant_id": rid, "name": names[rid], "order_count": count}
        for rid, count in visits.most_common(3)
    ]

    quantities: Counter[str] = Counter()
    dish_names: dict[str, str] = {}
    # Friends' group-cart additions are not the host's taste.
    for item in await db.scalars(
        select(OrderItem).where(
            OrderItem.order_id.in_([o.id for o in orders]), OrderItem.added_by.is_(None)
        )
    ):
        quantities[item.dish_id] += item.quantity
        dish_names[item.dish_id] = item.dish_name
    frequent = [
        {"dish_id": did, "name": dish_names[did], "total_quantity": qty}
        for did, qty in quantities.most_common(5)
    ]

    usual = f"You order most from {favorites[0]['name']}"
    if frequent:
        usual += f"; your usual is {frequent[0]['name']}"
    return {
        "total_orders": len(orders),
        "favorite_restaurants": favorites,
        "frequent_dishes": frequent,
        "usual_summary": usual + ".",
    }
