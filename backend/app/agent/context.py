"""Time-of-day, weather and preference context for Genie and the web UI."""
import logging
import time
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import CITY_DEFAULT_COORDS, normalize_city
from app.models import User
from app.services import commerce

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30), "IST")
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_TIMEOUT_SECONDS = 2.5
WEATHER_TTL_SECONDS = 30 * 60
# Failures are cached briefly so an outage does not slow every request.
WEATHER_FAILURE_TTL_SECONDS = 2 * 60

_weather_cache: dict[str, tuple[float, dict | None]] = {}

_RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}

# (start hour, period, cravings)
_MEALS = (
    (5, "Breakfast", ["idli", "dosa", "poha"]),
    (11, "Lunch", ["biryani", "thali", "dal and rice"]),
    (16, "Evening Snacks", ["chaat", "vada pav", "samosa"]),
    (19, "Dinner", ["curry", "biryani", "roti and sabzi"]),
    (23, "Late Night", ["rolls", "fried rice", "dessert"]),
)


def meal_context(now: datetime | None = None) -> dict:
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    period, cravings = _MEALS[-1][1], _MEALS[-1][2]  # before 05:00 is still late night
    for start, name, items in _MEALS:
        if local.hour >= start:
            period, cravings = name, items
    return {"meal_period": period, "cravings": cravings, "local_time": local.strftime("%H:%M IST")}


def describe_weather(temperature_c: float, precipitation_mm: float, weather_code: int) -> dict:
    if precipitation_mm > 0 or weather_code in _RAIN_CODES:
        condition, icon = "Rainy", "🌧️"
        suggestion = "Rainy out there: hot chai, pakoras, pav bhaji or something spicy and South Indian?"
    elif temperature_c > 32:
        condition, icon = "Hot", "🥵"
        suggestion = "It's hot: keep it light with a salad, fruit custard or a cool dessert."
    elif temperature_c < 20:
        condition, icon = "Cool", "🧥"
        suggestion = "Cool weather calls for warm North Indian food or a biryani."
    else:
        condition, icon = "Pleasant", "🌤️"
        suggestion = "Pleasant weather: a good day for your favourites."
    return {
        "temperature_c": temperature_c,
        "precipitation_mm": precipitation_mm,
        "condition": condition,
        "suggestion": suggestion,
        "pill": f"{icon} {round(temperature_c)}°C · {condition}",
    }


async def _fetch_weather(lat: float, lng: float) -> dict:
    params = {
        "latitude": lat,
        "longitude": lng,
        "current": "temperature_2m,precipitation,weather_code",
    }
    async with httpx.AsyncClient(timeout=WEATHER_TIMEOUT_SECONDS) as client:
        response = await client.get(OPEN_METEO_URL, params=params)
        response.raise_for_status()
        current = response.json()["current"]
    return describe_weather(
        float(current["temperature_2m"]),
        float(current["precipitation"]),
        int(current["weather_code"]),
    )


async def get_weather(city: str) -> dict | None:
    """Current weather for a supported city, or None. Never raises."""
    try:
        name = normalize_city(city)
    except ValueError:
        return None
    cached = _weather_cache.get(name)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    info = CITY_DEFAULT_COORDS[name]
    try:
        weather = await _fetch_weather(info.lat, info.lng)
        ttl = WEATHER_TTL_SECONDS
    except Exception as exc:  # weather is decoration; chat must carry on
        logger.info("Weather unavailable for %s: %s", name, exc)
        weather, ttl = None, WEATHER_FAILURE_TTL_SECONDS
    _weather_cache[name] = (time.monotonic() + ttl, weather)
    return weather


def _prompt_chips(user: User, preferences: dict, meal: dict, weather: dict | None) -> list[str]:
    prefix = {"jain": "Jain ", "veg": "veg "}.get(user.diet, "")
    chips: list[str] = []
    favorites = preferences.get("favorite_restaurants") or []
    if favorites:
        chips.append(f"Order my usual from {favorites[0]['name']}")
    if weather and weather["condition"] == "Hot":
        chips.append(f"A {prefix}dessert under ₹{min(user.default_budget, 200)}")
    elif weather and weather["condition"] == "Rainy":
        chips.append(f"Something spicy and {prefix}hot for a rainy day")
    chips.extend(
        [
            f"Kuch tasty {prefix}khana chahiye ₹{user.default_budget} ke andar",
            f"Something for {meal['meal_period'].lower()}: {prefix}{meal['cravings'][0]}",
            f"Something spicy under ₹{user.default_budget} in 30 minutes",
            f"A light {prefix}meal",
            f"A {prefix}dessert under ₹150",
        ]
    )
    return list(dict.fromkeys(chips))[:4]


async def get_contextual_suggestions(db: AsyncSession, user: User) -> dict:
    preferences = await commerce.get_user_order_preferences(db, user)
    weather = await get_weather(user.city)
    meal = meal_context()
    return {
        "city": user.city,
        "weather": weather,
        **meal,
        "usual_summary": preferences["usual_summary"],
        "has_past_orders": preferences["total_orders"] > 0,
        "preferences": preferences,
        "chips": _prompt_chips(user, preferences, meal, weather),
    }
