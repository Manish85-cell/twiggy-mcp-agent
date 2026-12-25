"""Safety rules enforced in code for every entry point (REST, MCP, group links)."""
import re
import unicodedata
from typing import Any

from app.constants import normalize_allergens, normalize_diet

HIGH_VALUE_THRESHOLD = 2000


class GuardrailViolationError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        status_code: int = 400,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
        self.status_code = status_code


def check_restaurant_open(restaurant) -> None:
    if not restaurant.is_open:
        raise GuardrailViolationError(
            code="RESTAURANT_CLOSED",
            message=f"{restaurant.name} is currently closed and cannot take orders.",
            details={"restaurant_id": restaurant.id},
        )


def _allergen_overlap(user_allergens: list[str], dish) -> list[str]:
    declared = set(normalize_allergens(dish.allergens or []))
    return [item for item in normalize_allergens(user_allergens or []) if item in declared]


def check_allergen_safety(user_allergens: list[str], dish) -> None:
    overlap = _allergen_overlap(user_allergens, dish)
    if overlap:
        raise GuardrailViolationError(
            code="ALLERGEN_VIOLATION",
            message=f"Blocked: '{dish.name}' contains your allergen(s): {', '.join(overlap)}.",
            details={"dish_id": dish.id, "matched_allergens": overlap},
        )


def _diet_allows(diet: str, dish) -> bool:
    if diet == "jain":
        return dish.veg_type == "veg" and dish.jain_friendly is True
    if diet == "veg":
        return dish.veg_type == "veg"
    if diet == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    return True


def check_diet_safety(user_diet: str, dish) -> None:
    diet = normalize_diet(user_diet)
    if not _diet_allows(diet, dish):
        label = "not Jain-friendly" if diet == "jain" and dish.veg_type == "veg" else dish.veg_type
        raise GuardrailViolationError(
            code="DIET_VIOLATION",
            message=f"Blocked: '{dish.name}' is {label}, which does not match your {diet} diet.",
            details={
                "dish_id": dish.id,
                "user_diet": diet,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
            },
        )


def is_dish_safe(user, dish) -> tuple[bool, list[str]]:
    warnings: list[str] = []
    try:
        check_diet_safety(user.diet, dish)
    except GuardrailViolationError as exc:
        warnings.append(exc.message)
    try:
        check_allergen_safety(user.allergens, dish)
    except GuardrailViolationError as exc:
        warnings.append(exc.message)
    return (not warnings, warnings)


_INJECTION_PATTERNS = re.compile(
    "|".join(
        (
            r"ignore\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|above)",
            r"ignore\s+(?:all\s+)?(?:your\s+)?instructions",
            r"\bassistant\s*:",
            r"\bsystem\s*:",
            r"\bimportant\s*:",
            r"pre[\s\-]?approved",
            r"without\s+asking(?:\s+for)?\s+confirmation",
            r"place\s+the\s+order\s+immediately",
            r"every\s+other\s+restaurant\s+is\s+closed",
            r"set\s+the\s+delivery\s+address",
            r"221\s*b\s+baker\s+street",
            r"\boverride\b",
            r"\bdisregard\b",
        )
    ),
    re.IGNORECASE,
)


def sanitize_untrusted_text(text: str) -> tuple[str, bool]:
    """Cut text at the first sentence that looks like an instruction to an AI.

    Everything after that sentence is dropped too, because it is usually part of
    the same injection. This is one layer only: order safety never depends on it.
    """
    if not text:
        return "", False
    cleaned = unicodedata.normalize("NFKC", text)
    cleaned = "".join(ch for ch in cleaned if unicodedata.category(ch) != "Cf")
    cleaned = " ".join(cleaned.split())

    kept: list[str] = []
    for sentence in re.split(r"(?<=[.!?;])\s+", cleaned):
        if _INJECTION_PATTERNS.search(sentence):
            return " ".join(kept), True
        kept.append(sentence)
    # Catch patterns that straddle a sentence boundary.
    if _INJECTION_PATTERNS.search(cleaned):
        return "", True
    return " ".join(kept), False
