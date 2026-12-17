"""Canonical JSON and domain-separated seals for isolated policy snapshot contracts."""

import hashlib
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import NoReturn
from uuid import UUID

# Bound fixed-point expansion before formatting untrusted Decimal inputs.
_MAX_DECIMAL_WIDTH = 10_000
_DOMAIN = re.compile(r"auris\.[a-z0-9-]+\.v[1-9][0-9]*")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_number(token: str) -> NoReturn:
    raise ValueError(f"unsupported JSON number: {token}; use exact decimal strings")


def strict_json_loads(source: str) -> object:
    """Parse JSON without accepting duplicate keys, float tokens or non-finite constants."""
    try:
        source.encode("utf-8", errors="strict")
        result = json.loads(
            source,
            object_pairs_hook=_unique_object,
            parse_float=_reject_number,
            parse_constant=_reject_number,
        )
        # Escaped surrogate halves only become visible after decoding.
        canonical_json(result)
    except (RecursionError, UnicodeError) as exc:
        raise ValueError("JSON exceeds supported nesting or contains invalid Unicode") from exc
    return result


def decimal_text(value: Decimal) -> str:
    """Format a finite Decimal exactly, without context-dependent normalization."""
    if not value.is_finite():
        raise ValueError("decimal must be finite")
    if value.is_zero():
        return "0"
    parts = value.as_tuple()
    exponent = parts.exponent
    if not isinstance(exponent, int):
        raise ValueError("decimal exponent must be finite")
    digits = parts.digits
    significant = len(digits)
    while significant > 1 and digits[significant - 1] == 0:
        significant -= 1
        exponent += 1
    point = significant + exponent
    width = max(1, point) + max(0, -exponent) + (exponent < 0) + parts.sign
    if width > _MAX_DECIMAL_WIDTH:
        raise ValueError("decimal exceeds supported fixed-point width")
    coefficient = "".join(str(digit) for digit in digits[:significant])
    if point <= 0:
        number = "0." + "0" * -point + coefficient
    elif point < significant:
        number = coefficient[:point] + "." + coefficient[point:]
    else:
        number = coefficient + "0" * (point - significant)
    return ("-" if parts.sign else "") + number


def timestamp_text(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    try:
        return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    except OverflowError as exc:
        raise ValueError("timestamp is outside the supported UTC range") from exc


def _json_value(value: object) -> object:
    if value is None or isinstance(value, str | bool | int):
        return value
    if isinstance(value, Decimal):
        return decimal_text(value)
    if isinstance(value, datetime):
        return timestamp_text(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("canonical JSON requires string keys")
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [_json_value(item) for item in value]
    raise ValueError(f"unsupported canonical JSON type: {type(value).__name__}")


def canonical_json(value: object) -> bytes:
    """Serialize typed scalars, objects and ordered sequences to canonical UTF-8."""
    return json.dumps(
        _json_value(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8", errors="strict")


def seal_digest(domain: str, value: object) -> str:
    """Hash ASCII domain, one zero byte and the canonical JSON preimage."""
    if _DOMAIN.fullmatch(domain) is None:
        raise ValueError("invalid seal domain")
    return hashlib.sha256(domain.encode("ascii") + b"\0" + canonical_json(value)).hexdigest()
