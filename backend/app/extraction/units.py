"""Units: detect them from the text around a number and convert money exactly.

Money is normalised to INR crore (the bank's working unit). Conversions are exact Decimal
arithmetic: 1,234.56 million -> 123.456 crore, nothing is rounded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class Unit(StrEnum):
    INR = "INR"
    INR_THOUSAND = "INR_thousand"
    INR_LAKH = "INR_lakh"
    INR_MILLION = "INR_million"
    INR_CRORE = "INR_crore"
    INR_BILLION = "INR_billion"
    INR_PER_SHARE = "INR_per_share"
    SHARES = "shares"
    PERCENT = "percent"
    TIMES = "times"
    DAYS = "days"
    MONTHS = "months"
    COUNT = "count"
    TEXT = "text"
    DATE = "date"
    DATETIME = "datetime"


# How many rupees one unit is.
_RUPEES_PER_UNIT: dict[Unit, Decimal] = {
    Unit.INR: Decimal(1),
    Unit.INR_THOUSAND: Decimal(1_000),
    Unit.INR_LAKH: Decimal(100_000),
    Unit.INR_MILLION: Decimal(1_000_000),
    Unit.INR_CRORE: Decimal(10_000_000),
    Unit.INR_BILLION: Decimal(1_000_000_000),
}

MONEY_UNITS = frozenset(_RUPEES_PER_UNIT)
CANONICAL_MONEY_UNIT = Unit.INR_CRORE


def is_money(unit: Unit) -> bool:
    return unit in MONEY_UNITS


def _require_amount(value: object) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"amount must be a finite Decimal, got {value!r}")


def to_crore(value: Decimal, unit: Unit) -> Decimal:
    """Exact conversion of a money amount to INR crore."""
    if unit not in _RUPEES_PER_UNIT:
        raise ValueError(f"{unit} is not a money unit")
    _require_amount(value)
    # Every supported money denomination differs from INR crore by an exact power of ten.
    # Shift the Decimal exponent to avoid ambient-context rounding for long source values.
    shifts = {
        Unit.INR: -7,
        Unit.INR_THOUSAND: -4,
        Unit.INR_LAKH: -2,
        Unit.INR_MILLION: -1,
        Unit.INR_CRORE: 0,
        Unit.INR_BILLION: 2,
    }
    sign, digits, exponent = value.as_tuple()
    return Decimal((sign, digits, int(exponent) + shifts[unit]))


def normalize(value: Decimal, unit: Unit) -> tuple[Decimal, Unit]:
    """Money -> INR crore; every other unit is already canonical."""
    Unit(unit)  # an unknown unit is an error, not something to pass through
    _require_amount(value)
    if is_money(unit):
        return to_crore(value, unit), CANONICAL_MONEY_UNIT
    return value, unit


_WORDS: dict[str, Unit] = {
    "thousand": Unit.INR_THOUSAND,
    "lakh": Unit.INR_LAKH,
    "lakhs": Unit.INR_LAKH,
    "lac": Unit.INR_LAKH,
    "lacs": Unit.INR_LAKH,
    "million": Unit.INR_MILLION,
    "millions": Unit.INR_MILLION,
    "mn": Unit.INR_MILLION,
    "crore": Unit.INR_CRORE,
    "crores": Unit.INR_CRORE,
    "cr": Unit.INR_CRORE,
    "crs": Unit.INR_CRORE,
    "billion": Unit.INR_BILLION,
    "bn": Unit.INR_BILLION,
}
_SCALE = "|".join(sorted(_WORDS, key=len, reverse=True))
_CUR = r"(?:₹|rs\.?|inr)"
# "₹ million", "Rs. in lakhs", "(in ₹ million)", "₹ in million", "INR crore"
_UNIT_PATTERNS = (
    re.compile(rf"(?:in\s*)?{_CUR}\s*(?:in\s*)?({_SCALE})\b", re.I),
    re.compile(rf"\bin\s+({_SCALE})\b", re.I),
    re.compile(rf"\b({_SCALE})\s*(?:of\s*)?{_CUR}", re.I),
)


@dataclass(frozen=True)
class DetectedUnit:
    unit: Unit
    text: str  # the words that said so, for the audit trail


def detect_money_unit(text: str) -> DetectedUnit | None:
    """Find a money unit stated in a header or caption such as '(in ₹ million)'."""
    for pattern in _UNIT_PATTERNS:
        match = pattern.search(text)
        if match:
            return DetectedUnit(_WORDS[match.group(1).lower()], match.group(0).strip())
    return None


def unit_after_number(text_after: str) -> Unit | None:
    """The unit word that directly follows a number: '500 Crore', '852.09 crs', '12 million'."""
    match = re.match(rf"\s*({_SCALE})\b", text_after, re.I)
    return _WORDS[match.group(1).lower()] if match else None


def unit_before_number(text_before: str) -> Unit | None:
    """'₹ 665 million' style prefixes where the scale word comes after the currency sign."""
    match = re.search(rf"{_CUR}\s*$", text_before, re.I)
    return Unit.INR if match else None
