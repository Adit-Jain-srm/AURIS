"""Deterministic return and capital-structure calculations."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import TypeGuard

from app.calculations.contracts import (
    BlockingReason,
    CalculationInput,
    CalculationResult,
    InputRequirement,
)
from app.calculations.validation import (
    ValidationIssue,
    ValidationReport,
    build_result,
    validate_inputs,
)
from app.extraction.periods import Period
from app.extraction.units import MONEY_UNITS, Unit, normalize

_RATIO_QUANTUM = Decimal("0.01")
_SUPPORTED_PERIOD_KINDS = {"FY", "STUB", "AS_AT"}


def calculate_roe(
    pat: CalculationInput | None,
    opening_equity: CalculationInput | None,
    closing_equity: CalculationInput | None,
) -> CalculationResult:
    """Calculate PAT / average shareholders' equity as a percentage."""
    field_keys = {
        "pat": "fin.pat",
        "opening_equity": "fin.total_equity",
        "closing_equity": "fin.total_equity",
    }
    supplied = (pat, opening_equity, closing_equity)
    report = validate_inputs(
        tuple(item for item in supplied if item is not None),
        [
            InputRequirement(field_keys["pat"], frozenset(MONEY_UNITS), require_period=True),
            InputRequirement(
                field_keys["opening_equity"], frozenset(MONEY_UNITS), require_period=True
            ),
        ],
        require_accounting_basis=True,
        require_same_entity=True,
    )
    issues = [issue for issue in report.issues if issue.reason != BlockingReason.MISSING_INPUT]

    _add_missing(
        issues,
        pat,
        field_key="fin.pat",
        label="PAT",
    )
    _add_missing(
        issues,
        opening_equity,
        field_key="fin.total_equity",
        label="opening shareholders' equity",
        expected_value="opening equity value",
    )
    _add_missing(
        issues,
        closing_equity,
        field_key="fin.total_equity",
        label="closing shareholders' equity",
        expected_value="closing equity value",
    )

    for item, expected_key in (
        (pat, "fin.pat"),
        (opening_equity, "fin.total_equity"),
        (closing_equity, "fin.total_equity"),
    ):
        if item is not None and item.field_key != expected_key:
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    item,
                    detail=f"expected field key {expected_key}",
                ),
            )

    normalized_items = tuple(_normalize_input(item) for item in supplied if item is not None)
    normalized = tuple(item for item, _ in normalized_items)
    for _, issue in normalized_items:
        if issue is not None:
            _append_unique(issues, issue)

    normalized_pat = _find(normalized, pat)
    normalized_opening = _find(normalized, opening_equity)
    normalized_closing = _find(normalized, closing_equity)

    if (
        normalized_pat is not None
        and normalized_opening is not None
        and normalized_closing is not None
        and _finite_values(normalized_pat, normalized_opening, normalized_closing)
        and not _roe_periods_match(normalized_pat, normalized_opening, normalized_closing)
    ):
        _append_unique(
            issues,
            _issue(
                BlockingReason.PERIOD_INCOMPATIBLE,
                field_key="fin.total_equity",
                expected_period=normalized_pat.period,
                actual_period=normalized_closing.period,
                detail=(
                    "PAT period must align with closing equity, and opening equity must "
                    "be an earlier compatible balance-sheet period"
                ),
            ),
        )

    average_equity: Decimal | None = None
    if (
        normalized_opening is not None
        and normalized_closing is not None
        and _is_finite(normalized_opening.value)
        and _is_finite(normalized_closing.value)
    ):
        average_equity = _average(normalized_opening.value, normalized_closing.value)
        if average_equity == Decimal(0):
            _append_unique(
                issues,
                _issue(
                    BlockingReason.ZERO_DENOMINATOR,
                    normalized_closing,
                    expected_value="positive average equity",
                    actual_value=average_equity,
                    detail="average shareholders' equity cannot be zero",
                ),
            )
        elif average_equity < Decimal(0):
            _append_unique(
                issues,
                _issue(
                    BlockingReason.NEGATIVE_DENOMINATOR,
                    normalized_closing,
                    expected_value="positive average equity",
                    actual_value=average_equity,
                    detail="average shareholders' equity cannot be negative",
                ),
            )

    final_report = ValidationReport(tuple(sorted(issues, key=_issue_sort_key)))
    if not final_report.valid:
        return build_result(
            metric_key="financial.roe_average_equity",
            unit=Unit.PERCENT,
            formula_id="financial.roe_average_equity.v1",
            formula_version="1",
            inputs=normalized,
            report=final_report,
        )

    assert normalized_pat is not None
    assert normalized_pat.value is not None
    assert average_equity is not None
    return build_result(
        metric_key="financial.roe_average_equity",
        unit=Unit.PERCENT,
        formula_id="financial.roe_average_equity.v1",
        formula_version="1",
        inputs=normalized,
        report=final_report,
        value=_ratio(normalized_pat.value, average_equity, percent=True),
    )


def calculate_debt_to_equity(
    long_term_borrowings: CalculationInput | None,
    short_term_borrowings: CalculationInput | None,
    total_equity: CalculationInput | None,
) -> CalculationResult:
    """Calculate borrowings divided by total shareholders' equity."""
    expected = (
        (long_term_borrowings, "fin.borrowings_long_term"),
        (short_term_borrowings, "fin.borrowings_short_term"),
        (total_equity, "fin.total_equity"),
    )
    supplied = tuple(item for item, _ in expected if item is not None)
    report = validate_inputs(
        supplied,
        [InputRequirement(key, frozenset(MONEY_UNITS), require_period=True) for _, key in expected],
        require_accounting_basis=True,
        require_same_entity=True,
    )
    issues = [issue for issue in report.issues if issue.reason != BlockingReason.MISSING_INPUT]

    for item, key in expected:
        _add_missing(issues, item, field_key=key, label=key, expected_value=f"{key} value")
        if item is not None and item.field_key != key:
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    item,
                    detail=f"expected field key {key}",
                ),
            )

    normalized_items = tuple(_normalize_input(item) for item in supplied)
    normalized = tuple(item for item, _ in normalized_items)
    for _, issue in normalized_items:
        if issue is not None:
            _append_unique(issues, issue)

    normalized_long = _find(normalized, long_term_borrowings)
    normalized_short = _find(normalized, short_term_borrowings)
    normalized_equity = _find(normalized, total_equity)

    for item, label in (
        (normalized_long, "long-term borrowings"),
        (normalized_short, "short-term borrowings"),
    ):
        if item is not None and _is_finite(item.value) and item.value < Decimal(0):
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    item,
                    expected_value="non-negative",
                    detail=f"{label} cannot be negative",
                ),
            )

    if (
        normalized_long is not None
        and normalized_short is not None
        and normalized_equity is not None
        and _finite_values(normalized_long, normalized_short, normalized_equity)
        and not _same_periods(normalized_long, normalized_short, normalized_equity)
    ):
        _append_unique(
            issues,
            _issue(
                BlockingReason.PERIOD_INCOMPATIBLE,
                field_key="fin.total_equity",
                expected_period=normalized_long.period,
                actual_period=normalized_equity.period,
                detail="all debt-to-equity inputs must use the exact same reporting period",
            ),
        )

    if normalized_equity is not None and _is_finite(normalized_equity.value):
        if normalized_equity.value == Decimal(0):
            _append_unique(
                issues,
                _issue(
                    BlockingReason.ZERO_DENOMINATOR,
                    normalized_equity,
                    expected_value="positive total equity",
                    detail="total shareholders' equity cannot be zero",
                ),
            )
        elif normalized_equity.value < Decimal(0):
            _append_unique(
                issues,
                _issue(
                    BlockingReason.NEGATIVE_DENOMINATOR,
                    normalized_equity,
                    expected_value="positive total equity",
                    detail="total shareholders' equity cannot be negative",
                ),
            )

    final_report = ValidationReport(tuple(sorted(issues, key=_issue_sort_key)))
    if not final_report.valid:
        return build_result(
            metric_key="financial.debt_to_equity",
            unit=Unit.TIMES,
            formula_id="financial.debt_to_equity.v1",
            formula_version="1",
            inputs=normalized,
            report=final_report,
        )

    assert normalized_long is not None
    assert normalized_short is not None
    assert normalized_equity is not None
    assert normalized_long.value is not None
    assert normalized_short.value is not None
    assert normalized_equity.value is not None
    return build_result(
        metric_key="financial.debt_to_equity",
        unit=Unit.TIMES,
        formula_id="financial.debt_to_equity.v1",
        formula_version="1",
        inputs=normalized,
        report=final_report,
        value=_ratio(
            normalized_long.value + normalized_short.value,
            normalized_equity.value,
            percent=False,
        ),
    )


def _add_missing(
    issues: list[ValidationIssue],
    item: CalculationInput | None,
    *,
    field_key: str,
    label: str,
    expected_value: str | None = None,
) -> None:
    if item is None or item.value is None:
        _append_unique(
            issues,
            _issue(
                BlockingReason.MISSING_INPUT,
                item,
                field_key=field_key,
                expected_value=expected_value or f"{label} value",
                actual_period=_period_metadata(item),
                detail=f"{label} input is missing or has no value",
            ),
        )


def _normalize_input(
    item: CalculationInput,
) -> tuple[CalculationInput, ValidationIssue | None]:
    if item.original_value is not None and not _is_finite(item.original_value):
        return item, _issue(
            BlockingReason.INVALID_FACT,
            item,
            actual_value=item.original_value,
            detail="original calculation value must be a finite Decimal",
        )
    if item.value is None or not _is_finite(item.value) or item.unit not in MONEY_UNITS:
        return item, None
    try:
        value, unit = normalize(item.value, item.unit)
    except (ArithmeticError, ValueError) as exc:
        return item, _issue(
            BlockingReason.UNIT_INCOMPATIBLE,
            item,
            detail=f"monetary value could not be normalized: {type(exc).__name__}",
        )
    if not _is_finite(value):
        return item, _issue(
            BlockingReason.INVALID_FACT,
            item,
            actual_value=value,
            detail="normalized calculation value must be a finite Decimal",
        )
    return (
        replace(
            item,
            value=value,
            unit=unit,
            original_value=item.original_value if item.original_value is not None else item.value,
            original_unit=item.original_unit or item.unit.value,
        ),
        None,
    )


def _roe_periods_match(
    pat: CalculationInput,
    opening: CalculationInput,
    closing: CalculationInput,
) -> bool:
    if not all(item.period_valid for item in (pat, opening, closing)):
        return False
    pat_period, opening_period, closing_period = pat.period, opening.period, closing.period
    if pat_period is None or opening_period is None or closing_period is None:
        return False
    if pat_period.kind not in {"FY", "STUB"}:
        return False
    if opening_period.kind != "AS_AT" or closing_period.kind != "AS_AT":
        return False
    if closing_period.end != pat_period.end:
        return False
    if pat_period.start is None:
        # No start date was recorded: only a full 12-month year may open on the same date a
        # year earlier (31-Mar-2026 -> 31-Mar-2025). A stub or any other length stays blocked.
        return opening_period.end == full_year_opening_date(pat_period)
    return opening_period.end == pat_period.start


def full_year_opening_date(period: Period) -> date | None:
    """Opening balance-sheet date for a full 12-month financial year with no recorded start.

    The same calendar date one year earlier. Anything that is not a 12-month year, or a
    29 February year-end with no equivalent date, has no safe opening date.
    """
    if period.kind != "FY" or period.months != 12:
        return None
    try:
        return period.end.replace(year=period.end.year - 1)
    except ValueError:
        return None


def _same_periods(*items: CalculationInput) -> bool:
    periods = set()
    for item in items:
        period = item.period
        if period is None or not item.period_valid or period.kind not in _SUPPORTED_PERIOD_KINDS:
            return False
        periods.add((period.kind, period.end, period.months))
    return len(periods) == 1


def _average(first: Decimal, second: Decimal) -> Decimal:
    precision = max(28, len(first.as_tuple().digits) + len(second.as_tuple().digits) + 16)
    with localcontext() as context:
        context.prec = precision
        return (first + second) / Decimal(2)


def _ratio(numerator: Decimal, denominator: Decimal, *, percent: bool) -> Decimal:
    precision = max(28, len(numerator.as_tuple().digits) + len(denominator.as_tuple().digits) + 16)
    with localcontext() as context:
        context.prec = precision
        scale = Decimal(100) if percent else Decimal(1)
        return (numerator / denominator * scale).quantize(_RATIO_QUANTUM, rounding=ROUND_HALF_UP)


def _finite_values(*items: CalculationInput) -> bool:
    return all(_is_finite(item.value) for item in items)


def _find(
    inputs: tuple[CalculationInput, ...], original: CalculationInput | None
) -> CalculationInput | None:
    if original is None:
        return None
    return next((item for item in inputs if item.field_id == original.field_id), None)


def _is_finite(value: Decimal | None) -> TypeGuard[Decimal]:
    return isinstance(value, Decimal) and value.is_finite()


def _period_metadata(item: CalculationInput | None) -> Period | str | None:
    if item is None:
        return None
    return item.period if item.period is not None else item.period_label


def _issue(
    reason: BlockingReason,
    item: CalculationInput | None = None,
    *,
    field_key: str | None = None,
    expected_value: Decimal | str | None = None,
    expected_period: Period | str | None = None,
    actual_value: Decimal | str | None = None,
    actual_period: Period | str | None = None,
    detail: str | None = None,
) -> ValidationIssue:
    return ValidationIssue(
        reason=reason,
        field_key=field_key or (item.field_key if item is not None else None),
        expected_value=expected_value,
        expected_period=expected_period,
        actual_value=actual_value
        if actual_value is not None
        else (item.value if item is not None else None),
        actual_unit=item.unit if item is not None else None,
        actual_period=actual_period if actual_period is not None else _period_metadata(item),
        detail=detail,
    )


def _append_unique(issues: list[ValidationIssue], issue: ValidationIssue) -> None:
    if issue not in issues:
        issues.append(issue)


def _issue_sort_key(issue: ValidationIssue) -> tuple[str, str, str, str]:
    return (
        issue.field_key or "",
        issue.reason.value,
        str(issue.actual_period or ""),
        str(issue.actual_value or ""),
    )
