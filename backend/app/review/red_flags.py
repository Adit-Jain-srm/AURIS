"""Red flags: patterns an appraiser would question, worked out by code from cited facts.

Read-only and rule based. Every check ends in one of three states: flagged, clear, or not
checked (with the reason), so a missing figure never reads as a clean bill of health. The
thresholds are screening prompts shown to the reader, not policy limits or a recommendation.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.extraction.catalog import get_spec
from app.models import Document, ExtractedField, ValidationStatus
from app.review.facts import active_fields

REVENUE = "fin.revenue_from_operations"
PAT = "fin.pat"
PBT = "fin.pbt"
OTHER_INCOME = "fin.other_income"
CASH_FLOW = "fin.operating_cash_flow"
RECEIVABLES = "fin.trade_receivables"
INVENTORIES = "fin.inventories"
DEBT_LONG = "fin.borrowings_long_term"
DEBT_SHORT = "fin.borrowings_short_term"
EBITDA = "kpi.ebitda"

_ANNUAL = re.compile(r"^FY\d{4}$")
_INTERIM = re.compile(r"^\d{1,2}M_to_(\d{4}-\d{2}-\d{2})$")
_HUNDRED = Decimal(100)
_STATEMENT = {
    REVENUE: "P&L",
    PAT: "P&L",
    PBT: "P&L",
    OTHER_INCOME: "P&L",
    CASH_FLOW: "Cash flow",
    RECEIVABLES: "Balance sheet",
    INVENTORIES: "Balance sheet",
    DEBT_LONG: "Balance sheet",
    DEBT_SHORT: "Balance sheet",
    EBITDA: "KPI table",
    "fin.total_income": "P&L",
    "fin.total_expenses": "P&L",
    "fin.pbt_before_exceptional": "P&L",
    "fin.tax_current": "P&L",
    "fin.tax_deferred": "P&L",
    "fin.total_assets": "Balance sheet",
    "fin.total_equity": "Balance sheet",
    "fin.total_liabilities": "Balance sheet",
    "fin.equity_share_capital": "Balance sheet",
    "fin.other_equity": "Balance sheet",
    "kpi.ebitda_margin": "KPI table",
    "kpi.pat_margin": "KPI table",
}


@dataclass(frozen=True)
class Input:
    field_key: str
    label: str
    period: str
    statement: str
    value: str
    unit: str
    needs_review: bool
    document_id: str | None
    filename: str | None
    page: int | None
    evidence_id: str | None


@dataclass
class Check:
    key: str
    topic: str  # neutral name, for a check that is clear or could not run
    title: str  # what is wrong, shown only when flagged
    rule: str
    status: str = "not_checked"  # flag | clear | not_checked
    severity: str | None = None  # high | watch
    findings: list[str] = field(default_factory=list)
    question: str | None = None
    reason: str | None = None
    inputs: list[Input] = field(default_factory=list)


@dataclass(frozen=True)
class _Point:
    value: Decimal
    source: Input


class Figures:
    """Issuer figures by (field, year label). A field whose sources differ is left out."""

    def __init__(self, rows: list[ExtractedField], filenames: dict[uuid.UUID, str]) -> None:
        year_ends: dict[date, str] = {
            row.period_end: row.period
            for row in rows
            if row.period and row.period_end and _ANNUAL.match(row.period)
        }
        seen: dict[tuple[str, str], dict[tuple[Decimal, str], _Point]] = {}
        interim_ends: dict[str, date] = {}
        balance_ends: dict[str, date] = {}
        for row in rows:
            if row.entity or not row.period or row.value_decimal_exact is None:
                continue
            if row.validation_status == ValidationStatus.PLACEHOLDER:
                continue
            interim = _INTERIM.match(row.period)
            if _ANNUAL.match(row.period):
                label = row.period
            elif interim:
                label = row.period
                interim_ends[label] = date.fromisoformat(interim.group(1))
            elif row.period.startswith("AS_AT_"):
                # A year-end balance sheet belongs to that year; a later one keeps its date.
                label = year_ends.get(row.period_end, row.period) if row.period_end else row.period
                if label == row.period and row.period_end:
                    balance_ends[label] = row.period_end
            else:
                continue
            value = Decimal(row.value_decimal_exact)
            unit = row.normalized_unit or ""
            source = Input(
                field_key=row.field_key,
                label=get_spec(row.field_key).label,
                period=label,
                statement=_STATEMENT.get(row.field_key, "Source"),
                value=row.value_decimal_exact,
                unit=unit,
                needs_review=row.validation_status == ValidationStatus.NEEDS_REVIEW,
                document_id=None if row.document_id is None else str(row.document_id),
                filename=filenames.get(row.document_id) if row.document_id else None,
                page=row.page_number,
                evidence_id=row.evidence_id,
            )
            seen.setdefault((row.field_key, label), {})[(value, unit)] = _Point(value, source)

        self.points = {key: next(iter(v.values())) for key, v in seen.items() if len(v) == 1}
        self.disputed = {key for key, v in seen.items() if len(v) > 1}
        self.years = sorted(set(year_ends.values()))
        last_year_end = max(year_ends) if year_ends else date.min
        later = [label for label, end in interim_ends.items() if end > last_year_end]
        self.interim = max(later, key=lambda label: interim_ends[label]) if later else None
        after = [label for label, end in balance_ends.items() if end > last_year_end]
        self.latest_balance = max(after, key=lambda label: balance_ends[label]) if after else None

    def get(self, key: str, period: str) -> _Point | None:
        return self.points.get((key, period))

    def together(self, keys: tuple[str, ...], period: str) -> list[_Point] | None:
        """The figures for one period, only when all are present in the same unit."""
        points = [self.get(key, period) for key in keys]
        if any(p is None for p in points):
            return None
        found = [p for p in points if p is not None]
        return found if len({p.source.unit for p in found}) == 1 else None

    def missing(self, keys: tuple[str, ...]) -> str:
        labels = " and ".join(get_spec(key).label.lower() for key in keys)
        if any(key in keys for key, _ in self.disputed):
            return f"Sources disagree on {labels}. Settle the conflict first."
        return f"Needs {labels} for comparable periods, and the documents do not give them."

    def pairs(self) -> list[tuple[str, str]]:
        """Consecutive financial years, as (earlier, later)."""
        following = zip(self.years, self.years[1:], strict=False)
        return [(a, b) for a, b in following if int(b[2:]) - int(a[2:]) == 1]


def _money(point: _Point) -> str:
    sign = "-" if point.value < 0 else ""
    amount = f"{abs(point.value):,.2f}"
    if point.source.unit == "INR_crore":
        return f"{sign}₹{amount} crore"
    return f"{sign}{amount}"


def _period_name(label: str) -> str:
    """'3M to 30 Jun 2026', 'as at 30 Jun 2026' or the financial year as it is."""
    if label.startswith("AS_AT_"):
        return f"as at {date.fromisoformat(label[6:]):%d %b %Y}"
    months, found, until = label.partition("M_to_")
    return f"{months}M to {date.fromisoformat(until):%d %b %Y}" if found else label


def _signed(pct: Decimal) -> str:
    return f"{pct:+.1f}%"


def _growth(before: Decimal, after: Decimal) -> Decimal | None:
    """Percentage change, only from a positive base (a change from zero or a loss has no rate)."""
    return (after - before) / before * _HUNDRED if before > 0 else None


def _finish(check: Check, assessed: int, facts: Figures, keys: tuple[str, ...]) -> Check:
    if check.findings:
        check.status = "flag"
        check.severity = check.severity or "watch"
    elif assessed:
        check.status = "clear"
        check.question = None
    else:
        check.question = None
        check.reason = facts.missing(keys)
    return check


def _flag(check: Check, finding: str, points: list[_Point], *, high: bool = False) -> None:
    check.findings.append(finding)
    if high:
        check.severity = "high"
    known = {(i.field_key, i.period) for i in check.inputs}
    check.inputs += [p.source for p in points if (p.source.field_key, p.source.period) not in known]


def _cash_conversion(facts: Figures) -> Check:
    check = Check(
        "cash_conversion",
        "Cash conversion",
        "Positive profit, weak cash conversion",
        "PAT > 0 and OCF / PAT < 0.5x. High when OCF < 0.",
        question="When will these earnings convert to cash, and what is tying up working capital?",
    )
    assessed = 0
    for year in [*facts.years, *([facts.interim] if facts.interim else [])]:
        found = facts.together((PAT, CASH_FLOW), year)
        if not found or found[0].value <= 0:
            continue
        assessed += 1
        pat, cash = found
        if cash.value < pat.value / 2:
            _flag(
                check,
                f"{_period_name(year)}: profit {_money(pat)}, operating cash flow {_money(cash)}.",
                found,
                high=cash.value < 0,
            )
    return _finish(check, assessed, facts, (PAT, CASH_FLOW))


def _outpaces_revenue(facts: Figures, key: str, check: Check, noun: str) -> Check:
    assessed = 0
    for before, after in facts.pairs():
        old = facts.together((key, REVENUE), before)
        new = facts.together((key, REVENUE), after)
        if not old or not new:
            continue
        item = _growth(old[0].value, new[0].value)
        revenue = _growth(old[1].value, new[1].value)
        if item is None or revenue is None:
            continue
        assessed += 1
        gap = item - revenue
        if item > 0 and gap > 20:
            _flag(
                check,
                f"{after}: {noun} {_signed(item)} while revenue {_signed(revenue)}.",
                [*old, *new],
                high=gap > 50,
            )
    return _finish(check, assessed, facts, (key, REVENUE))


def _receivables(facts: Figures) -> Check:
    check = Check(
        "receivables_growth",
        "Receivables against sales",
        "Receivables growing ahead of revenue",
        "Receivables growth - revenue growth > 20 pts, full years. High > 50 pts.",
        question="Which customers make up the increase, how old is it, and how much is collected?",
    )
    return _outpaces_revenue(facts, RECEIVABLES, check, "receivables")


def _inventory(facts: Figures) -> Check:
    check = Check(
        "inventory_growth",
        "Inventory against sales",
        "Inventory build-up ahead of revenue",
        "Inventory growth - revenue growth > 20 pts, full years. High > 50 pts.",
        question="What is in the added inventory, is there a firm order for it, and is any slow?",
    )
    return _outpaces_revenue(facts, INVENTORIES, check, "inventory")


def _revenue_decline(facts: Figures) -> Check:
    check = Check(
        "revenue_decline",
        "Sales trend",
        "Revenue contraction",
        "Revenue from operations down > 10%, full year on full year. High > 20%.",
        question="What caused the fall in revenue, and what orders in hand support a recovery?",
    )
    assessed = 0
    for before, after in facts.pairs():
        old = facts.together((REVENUE,), before)
        new = facts.together((REVENUE,), after)
        if not old or not new:
            continue
        change = _growth(old[0].value, new[0].value)
        if change is None:
            continue
        assessed += 1
        if change < -10:
            _flag(
                check,
                f"{after}: revenue {_signed(change)}, from {_money(old[0])} to {_money(new[0])}.",
                [*old, *new],
                high=change < -20,
            )
    return _finish(check, assessed, facts, (REVENUE,))


def _profit_decline(facts: Figures) -> Check:
    check = Check(
        "profit_decline",
        "Profit after tax",
        "Profit decline or swing to loss",
        "PAT down > 10%, full year on full year. High > 20% or a swing to loss.",
        question="How much of the fall in profit is one-off, and when does it recover?",
    )
    assessed = 0
    for before, after in facts.pairs():
        old = facts.together((PAT,), before)
        new = facts.together((PAT,), after)
        if not old or not new:
            continue
        change = _growth(old[0].value, new[0].value)
        if change is None:
            continue
        assessed += 1
        if change < -10:
            what = "swung to a loss" if new[0].value < 0 else f"{_signed(change)}"
            _flag(
                check,
                f"{after}: profit after tax {what}, from {_money(old[0])} to {_money(new[0])}.",
                [*old, *new],
                high=change < -20,
            )
    return _finish(check, assessed, facts, (PAT,))


def _debt(facts: Figures) -> Check:
    check = Check(
        "debt_growth",
        "Borrowings",
        "Rising borrowings",
        "Long + short term borrowings up > 20% between balance sheet dates. High > 50%.",
        question="What was the new borrowing used for, and will the issue proceeds repay it?",
    )
    assessed = 0
    spans = facts.pairs()
    if facts.latest_balance and facts.years:
        spans = [*spans, (facts.years[-1], facts.latest_balance)]
    for before, after in spans:
        old = facts.together((DEBT_LONG, DEBT_SHORT), before)
        new = facts.together((DEBT_LONG, DEBT_SHORT), after)
        if not old or not new:
            continue
        was = old[0].value + old[1].value
        now = new[0].value + new[1].value
        change = _growth(was, now)
        if change is None:
            continue
        assessed += 1
        if change > 20:
            _flag(
                check,
                f"{_period_name(after)}: total borrowings {_signed(change)} since {before}.",
                [*old, *new],
                high=change > 50,
            )
    return _finish(check, assessed, facts, (DEBT_LONG, DEBT_SHORT))


def _other_income(facts: Figures) -> Check:
    check = Check(
        "other_income",
        "Other income share",
        "High reliance on other income",
        "PBT > 0 and other income / PBT > 20%. High > 40%.",
        question="What is in other income, and how much of it will repeat after listing?",
    )
    assessed = 0
    for year in facts.years:
        found = facts.together((OTHER_INCOME, PBT), year)
        if not found or found[1].value <= 0:
            continue
        assessed += 1
        share = found[0].value / found[1].value * _HUNDRED
        if share > 20:
            _flag(
                check,
                f"{year}: other income is {share:.1f}% of profit before tax.",
                found,
                high=share > 40,
            )
    return _finish(check, assessed, facts, (OTHER_INCOME, PBT))


def _profit_jump(facts: Figures) -> Check:
    check = Check(
        "profit_jump",
        "Profit against sales",
        "Profit growth well ahead of revenue",
        "PAT growth - revenue growth > 25 pts, full years.",
        question="Which cost or one-off item explains the jump in profit before the issue?",
    )
    assessed = 0
    for before, after in facts.pairs():
        old = facts.together((PAT, REVENUE), before)
        new = facts.together((PAT, REVENUE), after)
        if not old or not new:
            continue
        profit = _growth(old[0].value, new[0].value)
        revenue = _growth(old[1].value, new[1].value)
        if profit is None or revenue is None:
            continue
        assessed += 1
        if profit - revenue > 25:
            _flag(
                check,
                f"{after}: profit {_signed(profit)} while revenue {_signed(revenue)}.",
                [*old, *new],
            )
    return _finish(check, assessed, facts, (PAT, REVENUE))


def _margin_swing(facts: Figures) -> Check:
    check = Check(
        "margin_swing",
        "Operating margin",
        "Sharp move in operating margin",
        "EBITDA margin moves > 5 pts against the previous full year. Part year may be seasonal.",
        question="What changed in pricing, mix or cost, and is the new margin sustainable?",
    )
    assessed = 0
    spans = facts.pairs()
    if facts.interim and facts.years:
        spans = [*spans, (facts.years[-1], facts.interim)]
    for before, after in spans:
        old = facts.together((EBITDA, REVENUE), before)
        new = facts.together((EBITDA, REVENUE), after)
        if not old or not new or old[1].value <= 0 or new[1].value <= 0:
            continue
        assessed += 1
        was = old[0].value / old[1].value * _HUNDRED
        now = new[0].value / new[1].value * _HUNDRED
        if abs(now - was) > 5:
            _flag(
                check,
                f"{_period_name(after)}: EBITDA margin {now:.1f}% against {was:.1f}% in {before}.",
                [*old, *new],
            )
    return _finish(check, assessed, facts, (EBITDA, REVENUE))


def _latest_loss(facts: Figures) -> Check:
    check = Check(
        "latest_loss",
        "Latest part-year result",
        "Loss in the latest part year",
        "PAT < 0 in a part-year period after the last full year.",
        question="What drove the latest loss, and how did the same months look a year earlier?",
    )
    period = facts.interim
    found = facts.together((PAT,), period) if period else None
    if period and found and found[0].value < 0:
        months, _, until = period.partition("M_to_")
        _flag(
            check,
            f"{months} months to {date.fromisoformat(until):%d %b %Y}: "
            f"loss after tax {_money(found[0])}.",
            found,
            high=True,
        )
    checked = _finish(check, 1 if found else 0, facts, (PAT,))
    if checked.status == "not_checked":
        checked.reason = "No part-year profit figure after the last full year."
    return checked


_CHECKS: tuple[Callable[[Figures], Check], ...] = (
    _cash_conversion,
    _latest_loss,
    _receivables,
    _inventory,
    _revenue_decline,
    _profit_decline,
    _debt,
    _other_income,
    _profit_jump,
    _margin_swing,
)
_ORDER = {("flag", "high"): 0, ("flag", "watch"): 1, ("clear", None): 2, ("not_checked", None): 3}


def red_flags(session: Session, run_id: uuid.UUID) -> list[Check]:
    """Every check for the run's current facts, the most serious first."""
    rows = active_fields(session, run_id)
    names = dict(session.execute(select(Document.id, Document.filename)).all())
    facts = Figures(rows, names)
    checks = [run(facts) for run in _CHECKS]
    return sorted(checks, key=lambda c: _ORDER[(c.status, c.severity)])
