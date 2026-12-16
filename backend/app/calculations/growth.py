"""Deterministic revenue and PAT growth calculations."""

from __future__ import annotations

from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal, localcontext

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


def calculate_revenue_growth(
    current: CalculationInput | None, previous: CalculationInput | None
) -> CalculationResult:
    """Calculate revenue growth from two comparable revenue facts."""
    return _calculate_growth(
        current,
        previous,
        field_key="fin.revenue_from_operations",
        metric_key="financial.revenue_growth",
        formula_id="financial.revenue_growth.v1",
        allow_negative_denominator=True,
    )


def calculate_pat_growth(
    current: CalculationInput | None, previous: CalculationInput | None
) -> CalculationResult:
    """Calculate PAT growth, blocking a prior-period loss."""
    return _calculate_growth(
        current,
        previous,
        field_key="fin.pat",
        metric_key="financial.pat_growth",
        formula_id="financial.pat_growth.v1",
        allow_negative_denominator=False,
    )


def _calculate_growth(
    current: CalculationInput | None,
    previous: CalculationInput | None,
    *,
    field_key: str,
    metric_key: str,
    formula_id: str,
    allow_negative_denominator: bool,
) -> CalculationResult:
    supplied = tuple(item for item in (current, previous) if item is not None)
    report = validate_inputs(
        supplied,
        [InputRequirement(field_key, frozenset(MONEY_UNITS), require_period=True)],
        require_accounting_basis=True,
        require_same_entity=True,
    )
    issues = [issue for issue in report.issues if issue.reason != BlockingReason.MISSING_INPUT]
    warnings: set[CalculationWarning] = set()

    if current is None or current.value is None:
        issues.append(
            _issue(
                BlockingReason.MISSING_INPUT,
                field_key=field_key,
                expected_value="current-period value",
                actual_period=_period_metadata(current),
                detail="current-period input is missing or has no value",
            )
        )
    if previous is None or previous.value is None:
        issues.append(
            _issue(
                BlockingReason.MISSING_INPUT,
                field_key=field_key,
                expected_value="previous-period value",
                actual_period=_period_metadata(previous),
                detail="previous-period input is missing or has no value",
            )
        )
    for item in supplied:
        if item.field_key != field_key:
            issues.append(_issue(BlockingReason.INVALID_FACT, item))

    normalized_items = tuple(_normalize_input(item) for item in supplied)
    normalized = tuple(item for item, _ in normalized_items)
    for _, issue in normalized_items:
        if issue is not None and issue not in issues:
            issues.append(issue)
    normalized_current = _find(normalized, current)
    normalized_previous = _find(normalized, previous)

    if (
        normalized_current is not None
        and normalized_current.value is not None
        and _is_finite(normalized_current.value)
        and normalized_current.value < Decimal(0)
        and field_key == "fin.revenue_from_operations"
    ):
        warnings.add(CalculationWarning.NEGATIVE_REVENUE)
    if (
        normalized_previous is not None
        and normalized_previous.value is not None
        and _is_finite(normalized_previous.value)
    ):
        if normalized_previous.value == Decimal(0):
            issues.append(
                _issue(
                    BlockingReason.ZERO_DENOMINATOR,
                    normalized_previous,
                    expected_value="non-zero",
                    detail="previous-period value cannot be zero",
                )
            )
        elif not allow_negative_denominator and normalized_previous.value < Decimal(0):
            issues.append(
                _issue(
                    BlockingReason.NEGATIVE_DENOMINATOR,
                    normalized_previous,
                    expected_value="non-negative",
                    detail="previous-period PAT cannot be negative",
                )
            )
        if normalized_previous.value < Decimal(0) and field_key == "fin.revenue_from_operations":
            warnings.add(CalculationWarning.NEGATIVE_REVENUE)

    if (
        current is not None
        and previous is not None
        and _is_finite(current.value)
        and _is_finite(previous.value)
        and not _comparable_periods(current, previous)
    ):
        issues.append(
            _period_issue(field_key, current, previous)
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

    assert normalized_current is not None
    assert normalized_previous is not None
    assert normalized_current.value is not None
    assert normalized_previous.value is not None
    return build_result(
        metric_key=metric_key,
        unit=Unit.PERCENT,
        formula_id=formula_id,
        formula_version="1",
        inputs=normalized,
        report=final_report,
        value=_growth(normalized_current.value, normalized_previous.value),
        warnings=sorted(warnings, key=lambda warning: warning.value),
    )


def _issue(
    reason: BlockingReason,
    item: CalculationInput | None = None,
    *,
    field_key: str | None = None,
    expected_value: Decimal | str | None = None,
    expected_unit: Unit | frozenset[Unit] | None = None,
    expected_period: Period | str | None = None,
    actual_value: Decimal | str | None = None,
    actual_unit: Unit | None = None,
    actual_period: Period | str | None = None,
    detail: str | None = None,
) -> ValidationIssue:
    return ValidationIssue(
        reason=reason,
        field_key=field_key or (item.field_key if item is not None else None),
        expected_value=expected_value,
        expected_unit=expected_unit,
        expected_period=expected_period,
        actual_value=actual_value if actual_value is not None else (
            item.value if item is not None else None
        ),
        actual_unit=actual_unit if actual_unit is not None else (
            item.unit if item is not None else None
        ),
        actual_period=actual_period if actual_period is not None else _period_metadata(item),
        detail=detail,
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


def _is_finite(value: Decimal | None) -> bool:
    return isinstance(value, Decimal) and value.is_finite()


def _period_metadata(item: CalculationInput | None) -> Period | str | None:
    if item is None:
        return None
    return item.period if item.period is not None else item.period_label


def _period_issue(
    field_key: str, current: CalculationInput, previous: CalculationInput
) -> ValidationIssue:
    return _issue(
        BlockingReason.PERIOD_INCOMPATIBLE,
        field_key=field_key,
        expected_period=previous.period,
        actual_period=current.period,
        detail="current and previous periods must have the same supported type and duration, "
        "and current must end after previous",
    )


def _find(
    inputs: tuple[CalculationInput, ...], original: CalculationInput | None
) -> CalculationInput | None:
    if original is None:
        return None
    return next((item for item in inputs if item.field_id == original.field_id), None)


def _comparable_periods(current: CalculationInput, previous: CalculationInput) -> bool:
    if not current.period_valid or not previous.period_valid:
        return False
    current_period, previous_period = current.period, previous.period
    if current_period is None or previous_period is None:
        return False
    if current_period.kind not in _SUPPORTED_PERIOD_KINDS:
        return False
    if previous_period.kind not in _SUPPORTED_PERIOD_KINDS:
        return False
    if current_period.months is None or previous_period.months is None:
        return False
    if current_period.kind == "FY" and current_period.months != 12:
        return False
    if previous_period.kind == "FY" and previous_period.months != 12:
        return False
    return (
        current_period.kind == previous_period.kind
        and current_period.months == previous_period.months
        and current_period.end > previous_period.end
        and current_period.label != previous_period.label
    )


def _growth(current: Decimal, previous: Decimal) -> Decimal:
    precision = max(28, len(current.as_tuple().digits) + len(previous.as_tuple().digits) + 16)
    with localcontext() as context:
        context.prec = precision
        raw = (current - previous) / previous * Decimal(100)
        return raw.quantize(_PERCENT_QUANTUM, rounding=ROUND_HALF_UP)


def _issue_sort_key(issue: ValidationIssue) -> tuple[str, str, str, str]:
    return (
        issue.field_key or "",
        issue.reason.value,
        str(issue.actual_period or ""),
        str(issue.actual_value or ""),
    )
