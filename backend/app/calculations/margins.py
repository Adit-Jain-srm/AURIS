"""Deterministic EBITDA and PAT margin calculations."""

from __future__ import annotations

from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import TypeGuard

from app.calculations.contracts import (
    BlockingReason,
    CalculationInput,
    CalculationResult,
    CalculationWarning,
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

_PERCENT_QUANTUM = Decimal("0.01")
_SUPPORTED_PERIOD_KINDS = {"FY", "STUB"}


def calculate_ebitda_margin(
    ebitda: CalculationInput | None,
    revenue: CalculationInput | None,
) -> CalculationResult:
    """Calculate EBITDA / revenue from operations as a percentage."""
    return _calculate_margin(
        ebitda,
        revenue,
        numerator_key="kpi.ebitda",
        denominator_key="fin.revenue_from_operations",
        numerator_label="EBITDA",
        denominator_label="revenue from operations",
        metric_key="financial.ebitda_margin",
        formula_id="financial.ebitda_margin.v1",
        negative_denominator_warning=CalculationWarning.NEGATIVE_REVENUE,
    )


def calculate_pat_margin(
    pat: CalculationInput | None,
    total_income: CalculationInput | None,
) -> CalculationResult:
    """Calculate PAT / total income as a percentage."""
    return _calculate_margin(
        pat,
        total_income,
        numerator_key="fin.pat",
        denominator_key="fin.total_income",
        numerator_label="PAT",
        denominator_label="total income",
        metric_key="financial.pat_margin_total_income",
        formula_id="financial.pat_margin_total_income.v1",
        negative_denominator_warning=CalculationWarning.NEGATIVE_TOTAL_INCOME,
    )


def _calculate_margin(
    numerator: CalculationInput | None,
    denominator: CalculationInput | None,
    *,
    numerator_key: str,
    denominator_key: str,
    numerator_label: str,
    denominator_label: str,
    metric_key: str,
    formula_id: str,
    negative_denominator_warning: CalculationWarning,
) -> CalculationResult:
    supplied = tuple(item for item in (numerator, denominator) if item is not None)
    report = validate_inputs(
        supplied,
        [
            InputRequirement(numerator_key, frozenset(MONEY_UNITS), require_period=True),
            InputRequirement(denominator_key, frozenset(MONEY_UNITS), require_period=True),
        ],
        require_accounting_basis=True,
        require_same_entity=True,
        denominator_keys=(denominator_key,),
        reject_negative_denominators=False,
    )
    issues = [issue for issue in report.issues if issue.reason != BlockingReason.MISSING_INPUT]
    warnings: set[CalculationWarning] = set()

    if numerator is None or numerator.value is None:
        issues.append(
            _issue(
                BlockingReason.MISSING_INPUT,
                field_key=numerator_key,
                expected_value="numerator value",
                actual_period=_period_metadata(numerator),
                detail=f"{numerator_label} input is missing or has no value",
            )
        )
    if denominator is None or denominator.value is None:
        issues.append(
            _issue(
                BlockingReason.MISSING_INPUT,
                field_key=denominator_key,
                expected_value="denominator value",
                actual_period=_period_metadata(denominator),
                detail=f"{denominator_label} input is missing or has no value",
            )
        )

    for item in supplied:
        expected_key = numerator_key if item is numerator else denominator_key
        if item.field_key != expected_key:
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    item,
                    detail=f"expected field key {expected_key}",
                ),
            )

    normalized_items = tuple(_normalize_input(item) for item in supplied)
    normalized = tuple(item for item, _ in normalized_items)
    for _, issue in normalized_items:
        if issue is not None:
            _append_unique(issues, issue)

    normalized_numerator = _find(normalized, numerator)
    normalized_denominator = _find(normalized, denominator)

    if (
        normalized_denominator is not None
        and _is_finite(normalized_denominator.value)
        and normalized_denominator.value < Decimal(0)
    ):
        warnings.add(negative_denominator_warning)

    if (
        normalized_numerator is not None
        and normalized_denominator is not None
        and _is_finite(normalized_numerator.value)
        and _is_finite(normalized_denominator.value)
        and normalized_denominator.value == Decimal(0)
        and not any(
            issue.reason == BlockingReason.ZERO_DENOMINATOR and issue.field_key == denominator_key
            for issue in issues
        )
    ):
        issues.append(
            _issue(
                BlockingReason.ZERO_DENOMINATOR,
                normalized_denominator,
                expected_value="non-zero",
                detail=f"{denominator_label} cannot be zero",
            )
        )

    if (
        normalized_numerator is not None
        and normalized_denominator is not None
        and _is_finite(normalized_numerator.value)
        and _is_finite(normalized_denominator.value)
        and normalized_numerator.period is not None
        and normalized_denominator.period is not None
        and normalized_numerator.period_valid
        and normalized_denominator.period_valid
        and not _matching_periods(normalized_numerator, normalized_denominator)
    ):
        _append_unique(
            issues,
            _issue(
                BlockingReason.PERIOD_INCOMPATIBLE,
                field_key=denominator_key,
                expected_period=normalized_numerator.period,
                actual_period=normalized_denominator.period,
                detail=(
                    "numerator and denominator must have the same supported period type, "
                    "end date, and duration"
                ),
            ),
        )

    final_report = ValidationReport(tuple(sorted(issues, key=_issue_sort_key)))
    if not final_report.valid:
        return build_result(
            metric_key=metric_key,
            unit=Unit.PERCENT,
            formula_id=formula_id,
            formula_version="1",
            inputs=normalized,
            report=final_report,
            warnings=sorted(warnings, key=lambda warning: warning.value),
        )

    assert normalized_numerator is not None
    assert normalized_denominator is not None
    assert normalized_numerator.value is not None
    assert normalized_denominator.value is not None
    return build_result(
        metric_key=metric_key,
        unit=Unit.PERCENT,
        formula_id=formula_id,
        formula_version="1",
        inputs=normalized,
        report=final_report,
        value=_margin(normalized_numerator.value, normalized_denominator.value),
        warnings=sorted(warnings, key=lambda warning: warning.value),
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


def _margin(numerator: Decimal, denominator: Decimal) -> Decimal:
    precision = max(
        28,
        len(numerator.as_tuple().digits) + len(denominator.as_tuple().digits) + 16,
    )
    with localcontext() as context:
        context.prec = precision
        raw = numerator / denominator * Decimal(100)
        return raw.quantize(_PERCENT_QUANTUM, rounding=ROUND_HALF_UP)


def _matching_periods(numerator: CalculationInput, denominator: CalculationInput) -> bool:
    if not numerator.period_valid or not denominator.period_valid:
        return False
    first, second = numerator.period, denominator.period
    if first is None or second is None:
        return False
    if first.kind not in _SUPPORTED_PERIOD_KINDS or second.kind not in _SUPPORTED_PERIOD_KINDS:
        return False
    if first.kind != second.kind or first.end != second.end or first.months != second.months:
        return False
    if first.start is not None and second.start is not None and first.start != second.start:
        return False
    return first.kind != "FY" or first.months == 12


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


def _issue_sort_key(issue: ValidationIssue) -> tuple[str, str, str, str]:
    return (
        issue.field_key or "",
        issue.reason.value,
        str(issue.actual_period or ""),
        str(issue.actual_value or ""),
    )
