"""Price what-if: the run's own facts with one price changed. Nothing is saved.

The price replaces the end of the price band it falls on (the cap if it is above the floor,
otherwise the floor), so the band stays valid and the same engine formulas run unchanged.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.calculations.contracts import CalculationResult
from app.calculations.service import run_calculations
from app.models import ExtractedField
from app.review.facts import active_canonical

FLOOR = "issue.price_band_low"
CAP = "issue.price_band_high"
MCAP_MIN = "policy.mainboard.post_issue_mcap_min"


@dataclass(frozen=True)
class WhatIf:
    price: Decimal | None
    floor: Decimal | None
    cap: Decimal | None
    pe: CalculationResult | None
    market_cap: CalculationResult | None
    mcap_min: Decimal | None
    blocked: str | None = None


def _one(session: Session, run_id: uuid.UUID, key: str) -> Decimal | None:
    rows = list(
        session.scalars(
            select(ExtractedField).where(active_canonical(run_id), ExtractedField.field_key == key)
        )
    )
    if len(rows) != 1 or rows[0].value_decimal_exact is None:
        return None
    return Decimal(rows[0].value_decimal_exact)


def price_what_if(session: Session, run_id: uuid.UUID, price: Decimal | None) -> WhatIf:
    """`price` None means the top of the band, as the run's own figures already show."""
    floor, cap = _one(session, run_id, FLOOR), _one(session, run_id, CAP)
    mcap_min = _one(session, run_id, MCAP_MIN)
    if floor is None or cap is None:
        return WhatIf(price, floor, cap, None, None, mcap_min, "the run has no single price band")
    price = cap if price is None else price
    side, key = ("cap", CAP) if price > floor else ("floor", FLOOR)
    results = {r.metric_key: r for r in run_calculations(session, run_id, override=(key, price))}
    return WhatIf(
        price,
        floor,
        cap,
        results.get(f"valuation.pe_{side}_diluted"),
        results.get(f"valuation.post_issue_market_cap_{side}"),
        mcap_min,
    )
