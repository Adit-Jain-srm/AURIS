"""Reading numbers exactly as printed in Indian offer documents.

Everything is `Decimal`; there are no floats anywhere in this module.

Handled: Western and Indian digit grouping (1,234,567 and 12,34,567), brackets for negatives
"(610.32)", dashes for nil "-", "NA", blanks "[●]" (the document has not fixed the value
yet), currency prefixes (₹, Rs., INR), percent signs, footnote markers (* # ^) and a printed
decimal count (used later to decide whether two values agree at the precision shown).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

Kind = Literal["number", "nil", "na", "placeholder"]

_MINUS = "-−‒–—"  # hyphen, minus sign, figure dash, en dash, em dash
# A blank is a bracket pair holding at most a stray symbol: [●] [•] [·] [] (fonts and OCR vary).
_BLANK = r"\[\s*[^\w\s\]]{0,2}\s*\]"
_PLACEHOLDER = re.compile(rf"^{_BLANK}$")

# Western grouping is tried first: "1,234,567" must not stop at "1,234".
_DIGITS = (
    r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?"  # 1,234,567.89
    r"|\d{1,3}(?:,\d{2})+,\d{3}(?:\.\d+)?"  # 12,34,567.89  (Indian)
    r"|\d+(?:\.\d+)?"  # 1234567.89
    r"|\.\d+)"  # .5
)
_MARKERS = r"[*#^†‡@~]+"
_CURRENCY = r"(?:₹|Rs\.?|INR)"

_CELL = re.compile(
    rf"""^\s*
    (?P<open>\()?\s*
    (?P<sign>[{_MINUS}])?\s*
    (?:{_CURRENCY}\s*)?
    (?P<digits>{_DIGITS})
    \s*(?P<pct>%)?\s*
    (?P<close>\))?
    \s*(?P<mark>{_MARKERS})?\s*$""",
    re.X,
)
_NA = {"na", "n.a.", "n.a", "n/a", "not applicable", "not available"}
_NIL = {"-", "–", "—", "−", "nil", "--", "‒"}

_FREE = re.compile(
    rf"""(?<![\w.,])
    (?P<sign>[{_MINUS}])?
    (?P<cur>{_CURRENCY}\s*)?
    (?P<digits>{_DIGITS})
    (?P<pct>\s*%)?
    (?![\w])""",
    re.X,
)


@dataclass(frozen=True)
class ParsedNumber:
    kind: Kind
    value: Decimal | None
    raw: str
    decimals: int = 0  # digits after the point as printed ("8.88" -> 2)
    is_percent: bool = False
    marker: str | None = None  # footnote marker such as "*" or "#"

    @property
    def is_value(self) -> bool:
        return self.kind in {"number", "nil"} and self.value is not None


def _to_decimal(digits: str) -> Decimal:
    try:
        return Decimal(digits.replace(",", ""))
    except InvalidOperation as exc:  # pragma: no cover - the regex only admits valid input
        raise ValueError(f"not a number: {digits!r}") from exc


def _decimals(digits: str) -> int:
    return len(digits.split(".", 1)[1]) if "." in digits else 0


def parse_cell(text: str) -> ParsedNumber | None:
    """Parse a whole table cell. Returns None if the cell is not a number-like value."""
    stripped = text.strip()
    if not stripped:
        return None
    if _PLACEHOLDER.match(stripped):
        return ParsedNumber("placeholder", None, stripped)
    lowered = stripped.lower().rstrip("*#^")
    if lowered in _NA:
        return ParsedNumber("na", None, stripped)
    if stripped in _NIL or lowered in _NIL:
        return ParsedNumber("nil", Decimal(0), stripped)

    match = _CELL.match(stripped)
    if match is None:
        return None
    opened, closed = match["open"], match["close"]
    if bool(opened) != bool(closed):
        return None  # unbalanced bracket: not a clean number
    value = _to_decimal(match["digits"])
    negative = bool(match["sign"]) or bool(opened)
    return ParsedNumber(
        "number",
        -value if negative else value,
        stripped,
        _decimals(match["digits"]),
        is_percent=bool(match["pct"]),
        marker=match["mark"],
    )


@dataclass(frozen=True)
class FoundNumber:
    number: ParsedNumber
    start: int
    end: int


def find_numbers(text: str) -> list[FoundNumber]:
    """Find numbers inside running text (no bracket-negatives: "(1)" is a footnote there)."""
    found: list[FoundNumber] = []
    for match in _FREE.finditer(text):
        value = _to_decimal(match["digits"])
        if match["sign"] and match.start("sign") > 0 and text[match.start("sign") - 1].isalnum():
            # "FY2024-2025" or "A-12": a hyphen joining two tokens is not a minus sign.
            sign_applies = False
        else:
            sign_applies = bool(match["sign"])
        found.append(
            FoundNumber(
                ParsedNumber(
                    "number",
                    -value if sign_applies else value,
                    match.group(0).strip(),
                    _decimals(match["digits"]),
                    is_percent=bool(match["pct"]),
                ),
                match.start(),
                match.end(),
            )
        )
    return found


def find_placeholders(text: str) -> list[tuple[int, int]]:
    """Spans of blanks such as ₹[●] million."""
    return [(m.start(), m.end()) for m in re.finditer(_BLANK, text)]


def agree_at_printed_precision(a: ParsedNumber, b: ParsedNumber) -> bool:
    """True if two printed values are the same number at the coarser of their precisions.

    "25.4" and "25.43" agree (25.43 rounds to 25.4); "25.41" and "25.43" do not.
    """
    if a.value is None or b.value is None:
        return False
    places = min(a.decimals, b.decimals)
    quantum = Decimal(1).scaleb(-places)
    return a.value.quantize(quantum) == b.value.quantize(quantum)
