"""Shared domain constants and input normalisers."""
import re
from typing import NamedTuple


class CityInfo(NamedTuple):
    lat: float
    lng: float
    default_address: str


CITY_DEFAULT_COORDS: dict[str, CityInfo] = {
    "Bengaluru": CityInfo(12.9716, 77.5946, "100 Feet Road, Indiranagar, Bengaluru"),
    "Mumbai": CityInfo(19.0760, 72.8777, "Linking Road, Bandra West, Mumbai"),
    "Delhi": CityInfo(28.6139, 77.2090, "Connaught Place, New Delhi"),
    "Hyderabad": CityInfo(17.3850, 78.4867, "Jubilee Hills Road 36, Hyderabad"),
    "Chennai": CityInfo(13.0827, 80.2707, "Anna Nagar 2nd Avenue, Chennai"),
    "Pune": CityInfo(18.5204, 73.8567, "Koregaon Park Lane 5, Pune"),
}

_CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
    "new delhi": "Delhi",
    "madras": "Chennai",
    "poona": "Pune",
}
_CITY_LOOKUP = {name.lower(): name for name in CITY_DEFAULT_COORDS} | _CITY_ALIASES

CANONICAL_ALLERGENS = ("peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish")

_ALLERGEN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "peanut": ("peanut",),
    "peanuts": ("peanut",),
    "groundnut": ("peanut",),
    "groundnuts": ("peanut",),
    "tree_nut": ("tree_nut",),
    "tree_nuts": ("tree_nut",),
    "treenut": ("tree_nut",),
    "treenuts": ("tree_nut",),
    "almond": ("tree_nut",),
    "almonds": ("tree_nut",),
    "cashew": ("tree_nut",),
    "cashews": ("tree_nut",),
    "walnut": ("tree_nut",),
    "walnuts": ("tree_nut",),
    "pistachio": ("tree_nut",),
    "pistachios": ("tree_nut",),
    "hazelnut": ("tree_nut",),
    "hazelnuts": ("tree_nut",),
    # "nuts" is ambiguous, so block both kinds.
    "nut": ("peanut", "tree_nut"),
    "nuts": ("peanut", "tree_nut"),
    "dairy": ("dairy",),
    "milk": ("dairy",),
    "lactose": ("dairy",),
    "paneer": ("dairy",),
    "cheese": ("dairy",),
    "butter": ("dairy",),
    "ghee": ("dairy",),
    "curd": ("dairy",),
    "gluten": ("gluten",),
    "wheat": ("gluten",),
    "soy": ("soy",),
    "soya": ("soy",),
    "soybean": ("soy",),
    "soybeans": ("soy",),
    "egg": ("egg",),
    "eggs": ("egg",),
    "shellfish": ("shellfish",),
    "shell_fish": ("shellfish",),
    "seafood": ("shellfish",),
    "prawn": ("shellfish",),
    "prawns": ("shellfish",),
    "shrimp": ("shellfish",),
    "shrimps": ("shellfish",),
    "crab": ("shellfish",),
    "lobster": ("shellfish",),
}

DIETS = ("veg", "jain", "eggetarian", "nonveg")

_DIET_SYNONYMS = {
    "veg": "veg",
    "vegetarian": "veg",
    "jain": "jain",
    "egg": "eggetarian",
    "eggetarian": "eggetarian",
    "nonveg": "nonveg",
    "non_veg": "nonveg",
    "non_vegetarian": "nonveg",
    "nonvegetarian": "nonveg",
}


def _slug(value: str) -> str:
    return re.sub(r"[\s\-]+", "_", value.strip().lower())


def normalize_city(city: str) -> str:
    """Return the canonical city name (case-insensitive) or raise ValueError."""
    key = " ".join(city.split()).lower()
    if key not in _CITY_LOOKUP:
        supported = ", ".join(CITY_DEFAULT_COORDS)
        raise ValueError(f"Unsupported city '{city}'. Supported cities: {supported}")
    return _CITY_LOOKUP[key]


def get_city_info(city: str) -> CityInfo:
    return CITY_DEFAULT_COORDS[normalize_city(city)]


def normalize_allergens(allergens: list[str]) -> list[str]:
    """Map synonyms to dataset keys, de-duplicated in first-seen order.

    Unrecognised entries are kept (slugified) because silently dropping a
    declared allergy would be unsafe.
    """
    result: list[str] = []
    for raw in allergens:
        key = _slug(raw)
        if not key or key in {"none", "no", "nil"}:
            continue
        for canonical in _ALLERGEN_SYNONYMS.get(key, (key,)):
            if canonical not in result:
                result.append(canonical)
    return result


def normalize_diet(diet: str) -> str:
    """Map a diet label to veg, jain, eggetarian or nonveg."""
    key = _slug(diet)
    if key not in _DIET_SYNONYMS:
        raise ValueError(f"Unsupported diet '{diet}'. Use one of: {', '.join(DIETS)}")
    return _DIET_SYNONYMS[key]
