"""Run-scoped orchestration for deterministic financial calculations."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, replace
from decimal import Decimal, DecimalException, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.calculations.anchor import ANCHOR_INPUTS, calculate_anchor
from app.calculations.contracts import (
    ENGINE_VERSION,
    BlockingReason,
    CalculationInput,
    CalculationLineage,
    CalculationResult,
    CalculationStatus,
    CalculationWarning,
)
from app.calculations.exposure import EXPOSURE_INPUTS, calculate_exposure
from app.calculations.growth import calculate_pat_growth, calculate_revenue_growth
from app.calculations.margins import calculate_ebitda_margin, calculate_pat_margin
from app.calculations.ratios import (
    calculate_debt_to_equity,
    calculate_roe,
    full_year_opening_date,
)
from app.calculations.share_capital import (
    calculate_bank_holding,
    calculate_free_float,
    calculate_post_issue_market_cap_cap,
    calculate_post_issue_market_cap_floor,
    calculate_post_issue_shares,
)
from app.calculations.validation import ValidationIssue
from app.calculations.valuation import (
    calculate_pe_cap_diluted,
    calculate_pe_floor_diluted,
)
from app.extraction.units import Unit
from app.models import ExtractedField, Metric, Run, ValidationStatus
from app.review.facts import active_canonical

_OUTPUT_UNITS = {
    "financial.revenue_growth": Unit.PERCENT,
    "financial.pat_growth": Unit.PERCENT,
    "financial.ebitda_margin": Unit.PERCENT,
    "financial.pat_margin_total_income": Unit.PERCENT,
    "financial.roe_average_equity": Unit.PERCENT,
    "financial.debt_to_equity": Unit.TIMES,
    "capital.post_issue_shares": Unit.SHARES,
    "holding.free_float_pct": Unit.PERCENT,
    "holding.bank_post_issue_pct": Unit.PERCENT,
    "valuation.post_issue_market_cap_floor": Unit.INR_CRORE,
    "valuation.post_issue_market_cap_cap": Unit.INR_CRORE,
    "valuation.pe_floor_diluted": Unit.TIMES,
    "valuation.pe_cap_diluted": Unit.TIMES,
}


_FY = re.compile(r"^FY\d{4}$")
_FLOW_KEYS = ("fin.revenue_from_operations", "fin.pat", "fin.total_income", "kpi.ebitda")
_BALANCE_KEYS = ("fin.total_equity", "fin.borrowings_long_term", "fin.borrowings_short_term")


@dataclass(frozen=True)
class PeriodChoice:
    """Which financial years the period-dependent metrics use.

    Left empty, the default rule applies: the latest full financial year is the current one
    and the year before it is the prior one. A part-year stub (e.g. ``3M_to_2026-06-30``) is
    never mixed with full years. A reviewer can name the years explicitly.
    """

    current: str | None = None
    prior: str | None = None


def _select_periods(
    by_key: dict[str, list[ExtractedField]], choice: PeriodChoice | None
) -> tuple[dict[str, list[ExtractedField]], dict[str, list[ExtractedField]], bool]:
    """Narrow ambiguous multi-period facts to the chosen years.

    Returns the facts for the current year, the facts for the current and prior year (for
    growth) and whether the default rule picked them. Keys with a single fact are left alone,
    so a one-period packet behaves as before. Nothing is guessed when a year is not found:
    the key becomes empty and the metric blocks as a missing input.
    """
    choice = choice or PeriodChoice()
    years = {
        row.period: row.period_end
        for key in _FLOW_KEYS
        for row in by_key.get(key, [])
        if row.period and _FY.match(row.period) and row.period_end is not None
    }
    ordered = sorted(years, key=lambda label: (years[label], label))
    current = choice.current or (ordered[-1] if ordered else None)
    if choice.prior:
        prior = choice.prior
    elif current in ordered and ordered.index(current) > 0:
        prior = ordered[ordered.index(current) - 1]
    else:
        prior = None
    defaulted = choice.current is None or choice.prior is None
    current_end = years.get(current) if current else None

    now = dict(by_key)
    pair = dict(by_key)
    for key in _FLOW_KEYS:
        rows = by_key.get(key, [])
        if len(rows) > 1:
            now[key] = [row for row in rows if row.period == current]
            pair[key] = [row for row in rows if row.period in (current, prior)]
    for key in _BALANCE_KEYS:
        rows = by_key.get(key, [])
        if len(rows) > 1:
            now[key] = [
                row for row in rows if row.period_end == current_end and row.period_months is None
            ]
    return now, pair, defaulted


def _note_default(result: CalculationResult, defaulted: bool, ambiguous: bool) -> CalculationResult:
    """Mark a result whose periods came from the default rule, so it is never a silent choice."""
    if (
        not (defaulted and ambiguous)
        or CalculationWarning.DEFAULT_PERIOD_SELECTED in result.warnings
    ):
        return result
    return replace(result, warnings=(*result.warnings, CalculationWarning.DEFAULT_PERIOD_SELECTED))


def run_calculations(
    session: Session,
    run_id: uuid.UUID,
    periods: PeriodChoice | None = None,
    *,
    override: tuple[str, Decimal] | None = None,
) -> tuple[CalculationResult, ...]:
    """Calculate one unambiguous run-scoped result per metric, blocking ambiguous selections.

    `override` (field key, value) replaces that fact's value in memory, for a what-if. It is
    never written anywhere; the caller must not persist results computed with it.
    """
    rows = list(
        session.scalars(
            select(ExtractedField)
            # Only the end of each correction chain: a superseded fact is kept, never used.
            .where(active_canonical(run_id))
            .order_by(
                ExtractedField.field_key,
                ExtractedField.period_end,
                ExtractedField.entity,
                ExtractedField.id,
            )
        )
    )
    all_by_key: dict[str, list[ExtractedField]] = {}
    for row in rows:
        all_by_key.setdefault(row.field_key, []).append(row)
    by_key, pair_by_key, defaulted = _select_periods(all_by_key, periods)
    ambiguous = {key for key in (*_FLOW_KEYS, *_BALANCE_KEYS) if len(all_by_key.get(key, [])) > 1}
    adapted: dict[uuid.UUID, tuple[CalculationInput, ValidationIssue | None]] = {
        row.id: _adapt(row) for row in rows
    }
    if override is not None:
        key, value = override
        for row in rows:
            if row.field_key == key:
                item, issue = adapted[row.id]
                adapted[row.id] = (replace(item, value=value), issue)

    results: list[CalculationResult] = []
    revenue_pair = _period_pair(
        pair_by_key.get("fin.revenue_from_operations", []),
        adapted,
        "financial.revenue_growth",
        "financial.revenue_growth.v1",
    )
    results.append(
        _with_adapter_issues(
            _safe_result(
                calculate_revenue_growth,
                "financial.revenue_growth",
                "financial.revenue_growth.v1",
                revenue_pair[:2],
            )
            if revenue_pair[2] is None
            else revenue_pair[2],
            revenue_pair[3],
        )
    )
    pat_pair = _period_pair(
        pair_by_key.get("fin.pat", []), adapted, "financial.pat_growth", "financial.pat_growth.v1"
    )
    results.append(
        _with_adapter_issues(
            _safe_result(
                calculate_pat_growth,
                "financial.pat_growth",
                "financial.pat_growth.v1",
                pat_pair[:2],
            )
            if pat_pair[2] is None
            else pat_pair[2],
            pat_pair[3],
        )
    )

    ebitda = _one(
        "kpi.ebitda", by_key, adapted, "financial.ebitda_margin", "financial.ebitda_margin.v1"
    )
    revenue = _one(
        "fin.revenue_from_operations",
        by_key,
        adapted,
        "financial.ebitda_margin",
        "financial.ebitda_margin.v1",
    )
    results.append(
        _selected_result(
            ebitda,
            revenue,
            calculate_ebitda_margin,
            "financial.ebitda_margin",
            "financial.ebitda_margin.v1",
        )
    )
    pat = _one(
        "fin.pat",
        by_key,
        adapted,
        "financial.pat_margin_total_income",
        "financial.pat_margin_total_income.v1",
    )
    income = _one(
        "fin.total_income",
        by_key,
        adapted,
        "financial.pat_margin_total_income",
        "financial.pat_margin_total_income.v1",
    )
    results.append(
        _selected_result(
            pat,
            income,
            calculate_pat_margin,
            "financial.pat_margin_total_income",
            "financial.pat_margin_total_income.v1",
        )
    )

    roe = _roe_inputs(
        {**by_key, "fin.total_equity": all_by_key.get("fin.total_equity", [])}, adapted
    )
    results.append(roe)
    debt_inputs = tuple(
        _one(key, by_key, adapted, "financial.debt_to_equity", "financial.debt_to_equity.v1")
        for key in ("fin.borrowings_long_term", "fin.borrowings_short_term", "fin.total_equity")
    )
    results.append(
        _selected_result(
            *debt_inputs,
            calculate_debt_to_equity,
            "financial.debt_to_equity",
            "financial.debt_to_equity.v1",
        )
    )

    shares = tuple(
        _one(key, by_key, adapted, "capital.post_issue_shares", "capital.post_issue_shares.v1")
        for key in (
            "capital.pre_offer_shares",
            "issue.fresh_issue_shares",
            "capital.post_offer_shares",
        )
    )
    results.append(
        _selected_result(
            *shares,
            calculate_post_issue_shares,
            "capital.post_issue_shares",
            "capital.post_issue_shares.v1",
        )
    )
    for holding_key, component_keys, calculate in (
        ("holding.free_float_pct", ("holding.free_float_shares",), calculate_free_float),
        (
            "holding.bank_post_issue_pct",
            ("holding.bank_existing_shares", "holding.bank_proposed_allotment_shares"),
            calculate_bank_holding,
        ),
    ):
        formula = f"{holding_key}.v1"
        components = tuple(
            _one(key, by_key, adapted, holding_key, formula) for key in component_keys
        )
        results.append(_selected_result(*shares, *components, calculate, holding_key, formula))
    floor = _one(
        "issue.price_band_low",
        by_key,
        adapted,
        "valuation.post_issue_market_cap_floor",
        "valuation.post_issue_market_cap_floor.v1",
    )
    cap = _one(
        "issue.price_band_high",
        by_key,
        adapted,
        "valuation.post_issue_market_cap_cap",
        "valuation.post_issue_market_cap_cap.v1",
    )
    market_selections = (*shares, floor, cap)
    market_block = next(
        (selection.blocked for selection in market_selections if selection.blocked is not None),
        None,
    )
    if market_block is None:
        market_inputs = (*tuple(selection.value for selection in shares), floor.value, cap.value)
        floor_result = _safe_result(
            calculate_post_issue_market_cap_floor,
            "valuation.post_issue_market_cap_floor",
            "valuation.post_issue_market_cap_floor.v1",
            market_inputs,
        )
        cap_result = _safe_result(
            calculate_post_issue_market_cap_cap,
            "valuation.post_issue_market_cap_cap",
            "valuation.post_issue_market_cap_cap.v1",
            market_inputs,
        )
    else:
        floor_result = _merge_blocked(
            market_block,
            market_selections,
            "valuation.post_issue_market_cap_floor",
            "valuation.post_issue_market_cap_floor.v1",
        )
        cap_result = _merge_blocked(
            market_block,
            market_selections,
            "valuation.post_issue_market_cap_cap",
            "valuation.post_issue_market_cap_cap.v1",
        )
    results.append(_with_adapter_issues(floor_result, _selected_issues(market_selections)))
    results.append(_with_adapter_issues(cap_result, _selected_issues(market_selections)))

    # The current catalogue defines published P/E on FY2026 diluted EPS. Do not use the
    # unperiodized weighted-average EPS field; if FY2026 is absent/ambiguous, the calculators block.
    eps_rows = [
        row
        for row in by_key.get("fin.eps_diluted", [])
        if row.period == "FY2026" and row.period_end is not None
    ]
    eps_pick = _one_from_rows(
        eps_rows,
        adapted,
        "fin.eps_diluted",
        "valuation.pe_floor_diluted",
        "valuation.pe_floor_diluted.v1",
    )
    results.append(
        _selected_result(
            eps_pick,
            floor,
            cap,
            calculate_pe_floor_diluted,
            "valuation.pe_floor_diluted",
            "valuation.pe_floor_diluted.v1",
        )
    )
    results.append(
        _selected_result(
            eps_pick,
            cap,
            floor,
            calculate_pe_cap_diluted,
            "valuation.pe_cap_diluted",
            "valuation.pe_cap_diluted.v1",
        )
    )
    anchor_rows = [row for key in ANCHOR_INPUTS for row in by_key.get(key, [])]
    for result in calculate_anchor([adapted[row.id][0] for row in anchor_rows]):
        issues = [issue for source in result.inputs if (issue := adapted[source.field_id][1])]
        results.append(_with_adapter_issues(result, issues))
    exposure_rows = [row for key in EXPOSURE_INPUTS for row in by_key.get(key, [])]
    for result in calculate_exposure([adapted[row.id][0] for row in exposure_rows]):
        issues = [issue for source in result.inputs if (issue := adapted[source.field_id][1])]
        results.append(_with_adapter_issues(result, issues))
    return tuple(_annotate(result, defaulted, ambiguous) for result in results)


_PERIOD_DEPENDENT = {
    "financial.revenue_growth": ("fin.revenue_from_operations",),
    "financial.pat_growth": ("fin.pat",),
    "financial.ebitda_margin": ("fin.revenue_from_operations", "kpi.ebitda"),
    "financial.pat_margin_total_income": ("fin.pat", "fin.total_income"),
    "financial.roe_average_equity": ("fin.pat", "fin.total_equity"),
    "financial.debt_to_equity": (
        "fin.borrowings_long_term",
        "fin.borrowings_short_term",
        "fin.total_equity",
    ),
}


def _annotate(result: CalculationResult, defaulted: bool, ambiguous: set[str]) -> CalculationResult:
    keys = _PERIOD_DEPENDENT.get(result.metric_key, ())
    return _note_default(result, defaulted, any(key in ambiguous for key in keys))


def refresh_run_metrics(
    session: Session, run_id: uuid.UUID, periods: PeriodChoice | None = None
) -> tuple[Metric, ...]:
    # Serialize refreshes with replacement of this run's source fields.
    if session.get(Run, run_id, with_for_update=True) is None:
        raise LookupError("run not found")
    rows = tuple(
        persist_result(session, run_id, result)
        for result in run_calculations(session, run_id, periods)
    )
    return rows


def persist_result(session: Session, run_id: uuid.UUID, result: CalculationResult) -> Metric:
    from app.calculations.persistence import persist_result as persist

    return persist(session, run_id, result)


def _period_pair(
    rows: list[ExtractedField], adapted: dict, metric_key: str, formula_id: str
) -> tuple[
    CalculationInput | None,
    CalculationInput | None,
    CalculationResult | None,
    list[ValidationIssue],
]:
    ordered = sorted(
        rows,
        key=lambda row: (row.period_end or row.created_at.date(), row.period or "", str(row.id)),
    )
    inputs = [adapted[row.id][0] for row in ordered]
    issues = [adapted[row.id][1] for row in ordered if adapted[row.id][1] is not None]
    if len(ordered) > 2:
        blocked = _blocked(
            metric_key,
            formula_id,
            inputs,
            BlockingReason.PERIOD_INCOMPATIBLE,
            "more than two canonical periods exist; choose comparison periods explicitly",
        )
        return None, None, blocked, issues
    current = inputs[-1] if inputs else None
    previous = inputs[0] if len(inputs) == 2 else None
    return current, previous, None, issues


def _one(key: str, by_key: dict, adapted: dict, metric_key: str, formula_id: str) -> _Selection:
    return _one_from_rows(by_key.get(key, []), adapted, key, metric_key, formula_id)


def _one_from_rows(
    rows: list[ExtractedField], adapted: dict, key: str, metric_key: str, formula_id: str
) -> _Selection:
    inputs = [adapted[row.id][0] for row in rows]
    issues = [adapted[row.id][1] for row in rows if adapted[row.id][1] is not None]
    if len(inputs) > 1:
        blocked = _blocked(
            metric_key,
            formula_id,
            inputs,
            BlockingReason.INVALID_FACT,
            f"multiple canonical facts for {key}; no period/entity/basis was selected",
        )
        return _Selection(None, blocked, issues)
    return _Selection(inputs[0] if inputs else None, None, issues)


class _Selection:
    def __init__(
        self,
        value: CalculationInput | None,
        blocked: CalculationResult | None,
        issues: list[ValidationIssue],
    ):
        self.value, self.blocked, self.issues = value, blocked, issues
        self.issue = bool(issues)


def _selected_result(*args: Any) -> CalculationResult:
    selections = args[:-3]
    calculator, metric_key, formula_id = args[-3:]
    blocked = next(
        (selection.blocked for selection in selections if selection.blocked is not None), None
    )
    if blocked is not None:
        result = _merge_blocked(blocked, selections, metric_key, formula_id)
    else:
        result = _safe_result(
            calculator, metric_key, formula_id, tuple(selection.value for selection in selections)
        )
    return _with_adapter_issues(
        result, [issue for selection in selections for issue in selection.issues]
    )


def _roe_inputs(by_key: dict, adapted: dict) -> CalculationResult:
    pats = by_key.get("fin.pat", [])
    if len(pats) != 1:
        selected = _one(
            "fin.pat",
            by_key,
            adapted,
            "financial.roe_average_equity",
            "financial.roe_average_equity.v1",
        )
        return selected.blocked or _with_adapter_issues(
            _safe_result(
                calculate_roe,
                "financial.roe_average_equity",
                "financial.roe_average_equity.v1",
                (selected.value, None, None),
            ),
            selected.issues,
        )
    pat = adapted[pats[0].id][0]
    period = pat.period
    opening_end = None if period is None else (period.start or full_year_opening_date(period))
    if period is None or opening_end is None:
        return _blocked(
            "financial.roe_average_equity",
            "financial.roe_average_equity.v1",
            (pat,),
            BlockingReason.PERIOD_INCOMPATIBLE,
            "PAT period boundaries are insufficient to select opening equity",
        )
    equities = by_key.get("fin.total_equity", [])
    opening_rows = [r for r in equities if r.period_end == opening_end and r.period_months is None]
    closing_rows = [r for r in equities if r.period_end == period.end and r.period_months is None]
    opening = _one_from_rows(
        opening_rows,
        adapted,
        "fin.total_equity",
        "financial.roe_average_equity",
        "financial.roe_average_equity.v1",
    )
    closing = _one_from_rows(
        closing_rows,
        adapted,
        "fin.total_equity",
        "financial.roe_average_equity",
        "financial.roe_average_equity.v1",
    )
    result = (
        opening.blocked
        or closing.blocked
        or _safe_result(
            calculate_roe,
            "financial.roe_average_equity",
            "financial.roe_average_equity.v1",
            (pat, opening.value, closing.value),
        )
    )
    return _with_adapter_issues(result, [adapted[pats[0].id][1], *opening.issues, *closing.issues])


def _adapt(row: ExtractedField) -> tuple[CalculationInput, ValidationIssue | None]:
    try:
        item = CalculationInput.from_extracted_field(row)
        missing = [
            name
            for name in ("value_decimal_exact", "original_value_exact")
            if getattr(row, name, None) is None
        ]
        if item.value is not None and missing:
            return replace(item, validation_status=ValidationStatus.INVALID), ValidationIssue(
                BlockingReason.INVALID_FACT,
                field_key=row.field_key,
                actual_value=str(row.value_decimal),
                actual_unit=item.unit,
                actual_period=item.period or item.period_label,
                detail=(
                    "exact extracted Decimal text is unavailable; "
                    f"missing {', '.join(missing)}. Legacy Numeric precision is unsafe."
                ),
            )
        return item, None
    except (InvalidOperation, TypeError, ValueError) as exc:
        numeric_value = row.value_decimal
        original_value = row.original_value
        if not isinstance(numeric_value, Decimal) or not numeric_value.is_finite():
            numeric_value = None
        if not isinstance(original_value, Decimal) or not original_value.is_finite():
            original_value = None
        item = CalculationInput(
            field_id=row.id,
            field_key=row.field_key,
            value=numeric_value,
            unit=_unit(row.normalized_unit),
            period=None,
            accounting_basis=row.accounting_basis,
            entity=row.entity,
            evidence_id=row.evidence_id,
            role=row.role,
            validation_status=ValidationStatus.INVALID,
            document_id=row.document_id,
            period_label=row.period,
            period_valid=False,
            original_value=original_value,
            original_unit=row.original_unit,
        )
        return item, ValidationIssue(
            BlockingReason.INVALID_FACT,
            field_key=row.field_key,
            actual_value=(
                getattr(row, "value_decimal_exact", None)
                or getattr(row, "original_value_exact", None)
            ),
            actual_unit=item.unit,
            actual_period=row.period,
            detail=(
                f"extracted Decimal text could not be adapted: {type(exc).__name__}; "
                f"normalized={getattr(row, 'value_decimal_exact', None)!r}, "
                f"original={getattr(row, 'original_value_exact', None)!r}"
            ),
        )


def _unit(value: str | None) -> Unit | None:
    try:
        return Unit(value) if value else None
    except ValueError:
        return None


def _with_adapter_issues(
    result: CalculationResult, issues: list[ValidationIssue] | None
) -> CalculationResult:
    extras = [issue for issue in (issues or []) if issue is not None]
    if not extras:
        return result
    merged = tuple(
        sorted(
            set((*result.validation_issues, *extras)),
            key=lambda item: (
                item.field_key or "",
                item.reason.value,
                str(item.actual_period or ""),
                str(item.actual_value or ""),
            ),
        )
    )
    reasons = tuple(
        sorted(
            {*result.blocking_reasons, *(item.reason for item in extras)},
            key=lambda reason: reason.value,
        )
    )
    return replace(
        result,
        value=None,
        status=CalculationStatus.BLOCKED,
        blocking_reasons=reasons,
        validation_issues=merged,
    )


def _selected_issues(selections: tuple[_Selection, ...]) -> list[ValidationIssue]:
    return [issue for selection in selections for issue in selection.issues]


def _adapter_block(
    metric_key: str, formula_id: str, selections: tuple[_Selection, ...]
) -> CalculationResult:
    blocked = next((selection.blocked for selection in selections if selection.blocked), None)
    return blocked or _blocked(
        metric_key,
        formula_id,
        [s.value for s in selections if s.value is not None],
        BlockingReason.INVALID_FACT,
        "input could not be adapted safely",
    )


def _merge_blocked(
    blocked: CalculationResult, selections: tuple[_Selection, ...], metric_key: str, formula_id: str
) -> CalculationResult:
    lineage_by_id = {item.field_id: item for item in blocked.inputs}
    issues = list(blocked.validation_issues)
    reasons = set(blocked.blocking_reasons)
    for selection in selections:
        if selection.value is not None:
            lineage_by_id[selection.value.field_id] = CalculationLineage.from_input(selection.value)
        if selection.blocked is not None:
            lineage_by_id.update({item.field_id: item for item in selection.blocked.inputs})
            issues.extend(selection.blocked.validation_issues)
            reasons.update(selection.blocked.blocking_reasons)
    return replace(
        blocked,
        metric_key=metric_key,
        formula_id=formula_id,
        unit=_OUTPUT_UNITS.get(metric_key, blocked.unit),
        inputs=tuple(
            sorted(
                lineage_by_id.values(),
                key=lambda item: (
                    item.field_key,
                    item.period.label if item.period else "",
                    str(item.field_id),
                ),
            )
        ),
        blocking_reasons=tuple(sorted(reasons, key=lambda reason: reason.value)),
        validation_issues=tuple(
            sorted(
                set(issues),
                key=lambda issue: (
                    issue.field_key or "",
                    issue.reason.value,
                    str(issue.actual_period or ""),
                    str(issue.actual_value or ""),
                ),
            )
        ),
    )


def _blocked(
    metric_key: str,
    formula_id: str,
    inputs: list[CalculationInput] | tuple,
    reason: BlockingReason,
    detail: str,
) -> CalculationResult:
    issue = ValidationIssue(reason, detail=detail)
    return CalculationResult(
        metric_key=metric_key,
        value=None,
        unit=_OUTPUT_UNITS.get(metric_key),
        formula_id=formula_id,
        formula_version="1",
        engine_version=ENGINE_VERSION,
        status=CalculationStatus.BLOCKED,
        inputs=tuple(CalculationLineage.from_input(item) for item in inputs),
        blocking_reasons=(reason,),
        validation_issues=(issue,),
    )


def _safe_result(
    calculator: Any, metric_key: str, formula_id: str, inputs: tuple[CalculationInput | None, ...]
) -> CalculationResult:
    try:
        return calculator(*inputs)
    except (DecimalException, OverflowError) as exc:
        valid_inputs = tuple(item for item in inputs if item is not None)
        return _blocked(
            metric_key,
            formula_id,
            valid_inputs,
            BlockingReason.INVALID_FACT,
            f"Decimal calculation arithmetic failed safely: {type(exc).__name__}",
        )
