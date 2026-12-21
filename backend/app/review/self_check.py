"""Self-check: do the figures that were read agree with each other?

A statement prints totals and their parts. When the parts read from a page add up to the total
read from it, that is evidence both were read correctly; when they do not, somebody should look.
It proves nothing about a figure that takes part in no identity. Read-only.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document
from app.review.facts import active_fields
from app.review.red_flags import Figures, Input, _period_name

# Printed figures are rounded to two decimals, so a sum may be a paisa-level step out.
_TOLERANCE = Decimal("0.01")  # in the figures' own unit (crore, or percentage points)


@dataclass(frozen=True)
class Result:
    period: str
    period_name: str
    ok: bool
    printed: str  # the total as read
    worked: str  # the same total worked out from its parts
    difference: str
    inputs: list[Input]


@dataclass
class Identity:
    key: str
    title: str
    results: list[Result] = field(default_factory=list)


@dataclass(frozen=True)
class _Rule:
    key: str
    title: str
    total: str
    parts: tuple[tuple[str, int], ...]  # (field, +1 or -1)
    balance: bool = False


_SUMS = (
    _Rule(
        "balance_sheet",
        "Total assets = total equity + total liabilities",
        "fin.total_assets",
        (("fin.total_equity", 1), ("fin.total_liabilities", 1)),
        balance=True,
    ),
    _Rule(
        "equity",
        "Total equity = share capital + other equity",
        "fin.total_equity",
        (("fin.equity_share_capital", 1), ("fin.other_equity", 1)),
        balance=True,
    ),
    _Rule(
        "total_income",
        "Total income = revenue from operations + other income",
        "fin.total_income",
        (("fin.revenue_from_operations", 1), ("fin.other_income", 1)),
    ),
    _Rule(
        "pbt",
        "Profit before exceptional items and tax = total income - total expenses",
        "fin.pbt_before_exceptional",
        (("fin.total_income", 1), ("fin.total_expenses", -1)),
    ),
    _Rule(
        "pat",
        "Profit after tax = profit before tax - current tax - deferred tax",
        "fin.pat",
        (("fin.pbt", 1), ("fin.tax_current", -1), ("fin.tax_deferred", -1)),
    ),
)

# (key, title, printed margin, numerator, denominator)
_MARGINS = (
    (
        "ebitda_margin",
        "Printed EBITDA margin = EBITDA / revenue",
        "kpi.ebitda_margin",
        "kpi.ebitda",
        "fin.revenue_from_operations",
    ),
    (
        "pat_margin",
        "Printed PAT margin = profit after tax / total income",
        "kpi.pat_margin",
        "fin.pat",
        "fin.total_income",
    ),
)


def _result(period: str, printed: Decimal, worked: Decimal, inputs: list[Input]) -> Result:
    return Result(
        period=period,
        period_name=_period_name(period),
        ok=abs(printed - worked) <= _TOLERANCE,
        printed=f"{printed:.2f}",
        worked=f"{worked:.2f}",
        difference=f"{abs(printed - worked):.2f}",
        inputs=inputs,
    )


def self_check(session: Session, run_id: uuid.UUID) -> list[Identity]:
    """Every identity with the periods it could be tried on. No periods means not checked."""
    names = dict(session.execute(select(Document.id, Document.filename)).all())
    facts = Figures(active_fields(session, run_id), names)
    flows = [*facts.years, *([facts.interim] if facts.interim else [])]
    balances = [*facts.years, *([facts.latest_balance] if facts.latest_balance else [])]

    out: list[Identity] = []
    for rule in _SUMS:
        identity = Identity(rule.key, rule.title)
        keys = (rule.total, *(key for key, _ in rule.parts))
        for period in balances if rule.balance else flows:
            points = facts.together(keys, period)
            if not points:
                continue
            total, *parts = points
            worked = sum(
                (sign * point.value for (_, sign), point in zip(rule.parts, parts, strict=True)),
                Decimal(0),
            )
            identity.results.append(
                _result(period, total.value, worked, [p.source for p in points])
            )
        out.append(identity)

    for key, title, margin_key, top_key, bottom_key in _MARGINS:
        identity = Identity(key, title)
        for period in flows:
            margin = facts.get(margin_key, period)
            pair = facts.together((top_key, bottom_key), period)
            if not margin or not pair or pair[1].value == 0:
                continue
            worked = pair[0].value / pair[1].value * 100
            identity.results.append(
                _result(period, margin.value, worked, [margin.source, *(p.source for p in pair)])
            )
        out.append(identity)
    return out
