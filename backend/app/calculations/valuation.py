"""Diluted-EPS price-band P/E calculations."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, DecimalException, localcontext

from app.calculations.contracts import (
    ENGINE_VERSION,
    BlockingReason,
    CalculationInput,
    CalculationLineage,
    CalculationResult,
    CalculationStatus,
    InputRequirement,
)
from app.calculations.share_capital import price_band_issues
from app.calculations.validation import (
    ValidationIssue,
    ValidationReport,
    build_result,
    validate_inputs,
)
from app.extraction.units import Unit

_EPS = "fin.eps_diluted"
_LOW = "issue.price_band_low"
_HIGH = "issue.price_band_high"


def calculate_pe_floor_diluted(
    diluted_eps: CalculationInput | None,
    price_floor: CalculationInput | None,
    price_cap: CalculationInput | None = None,
) -> CalculationResult:
    return _calculate_pe(
        diluted_eps,
        price_floor,
        price_cap,
        _LOW,
        "valuation.pe_floor_diluted",
        "valuation.pe_floor_diluted.v1",
    )


def calculate_pe_cap_diluted(
    diluted_eps: CalculationInput | None,
    price_cap: CalculationInput | None,
    price_floor: CalculationInput | None = None,
) -> CalculationResult:
    return _calculate_pe(
        diluted_eps,
        price_cap,
        price_floor,
        _HIGH,
        "valuation.pe_cap_diluted",
        "valuation.pe_cap_diluted.v1",
    )


def _calculate_pe(
    eps: CalculationInput | None,
    price: CalculationInput | None,
    other_price: CalculationInput | None,
    price_key: str,
    metric_key: str,
    formula_id: str,
) -> CalculationResult:
    supplied = tuple(item for item in (eps, price, other_price) if item is not None)
    report = validate_inputs(
        supplied,
        [
            InputRequirement(_EPS, Unit.INR_PER_SHARE, require_period=True),
            InputRequirement(price_key, Unit.INR_PER_SHARE),
        ],
        require_same_entity=True,
    )
    issues = [issue for issue in report.issues if issue.reason != BlockingReason.MISSING_INPUT]
    if other_price is not None:
        floor, cap = (price, other_price) if price_key == _LOW else (other_price, price)
        issues.extend(price_band_issues(floor, cap))
    for item, key in ((eps, _EPS), (price, price_key)):
        if item is None or item.value is None:
            issues.append(
                ValidationIssue(
                    BlockingReason.MISSING_INPUT,
                    field_key=key,
                    expected_value=f"{key} value",
                    detail=f"required diluted-EPS P/E input {key} is missing",
                )
            )
        elif item.field_key != key:
            issues.append(
                ValidationIssue(
                    BlockingReason.INVALID_FACT,
                    field_key=key,
                    expected_value=key,
                    actual_value=item.value,
                    actual_unit=item.unit,
                    actual_period=item.period or item.period_label,
                    detail=f"expected canonical field key {key}",
                )
            )
    if eps is not None and eps.period is not None and eps.period.kind != "FY":
        issues.append(
            ValidationIssue(
                BlockingReason.PERIOD_INCOMPATIBLE,
                field_key=_EPS,
                expected_period="FY2026 diluted EPS",
                actual_period=eps.period,
                detail="catalogued reported P/E basis is diluted FY2026 EPS",
            )
        )
    if eps is not None and eps.period is not None and eps.period.label != "FY2026":
        issues.append(
            ValidationIssue(
                BlockingReason.PERIOD_INCOMPATIBLE,
                field_key=_EPS,
                expected_period="FY2026",
                actual_period=eps.period,
                detail="catalogued reported P/E basis is diluted FY2026 EPS",
            )
        )
    for item, label in ((eps, "diluted EPS"), (price, "price-band price")):
        if item is not None and isinstance(item.value, Decimal) and item.value.is_finite():
            if item.value == 0:
                issues.append(
                    ValidationIssue(
                        BlockingReason.ZERO_DENOMINATOR
                        if label == "diluted EPS"
                        else BlockingReason.INVALID_FACT,
                        field_key=item.field_key,
                        expected_value="positive",
                        actual_value=item.value,
                        detail=f"{label} must be positive for a meaningful P/E",
                    )
                )
            elif item.value < 0:
                issues.append(
                    ValidationIssue(
                        BlockingReason.NEGATIVE_DENOMINATOR
                        if label == "diluted EPS"
                        else BlockingReason.INVALID_FACT,
                        field_key=item.field_key,
                        expected_value="positive",
                        actual_value=item.value,
                        detail=f"{label} must be positive for a meaningful P/E",
                    )
                )
    final = ValidationReport(
        tuple(
            sorted(
                set(issues),
                key=lambda issue: (
                    issue.field_key or "",
                    issue.reason.value,
                    str(issue.actual_period or ""),
                    str(issue.actual_value or ""),
                ),
            )
        )
    )
    if not final.valid:
        return build_result(
            metric_key=metric_key,
            unit=Unit.TIMES,
            formula_id=formula_id,
            formula_version="1",
            inputs=supplied,
            report=final,
        )
    assert (
        eps is not None and eps.value is not None and price is not None and price.value is not None
    )
    try:
        precision = max(
            28, len(price.value.as_tuple().digits) + len(eps.value.as_tuple().digits) + 16
        )
        with localcontext() as context:
            context.prec = precision
            value = (price.value / eps.value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except DecimalException as exc:
        issue = ValidationIssue(
            BlockingReason.INVALID_FACT,
            field_key=_EPS,
            actual_value=eps.value,
            actual_unit=eps.unit,
            actual_period=eps.period,
            detail=f"P/E arithmetic failed: {type(exc).__name__}",
        )
        return CalculationResult(
            metric_key=metric_key,
            value=None,
            unit=Unit.TIMES,
            formula_id=formula_id,
            formula_version="1",
            engine_version=ENGINE_VERSION,
            status=CalculationStatus.BLOCKED,
            inputs=tuple(CalculationLineage.from_input(item) for item in supplied),
            blocking_reasons=(BlockingReason.INVALID_FACT,),
            validation_issues=(issue,),
        )
    return build_result(
        metric_key=metric_key,
        unit=Unit.TIMES,
        formula_id=formula_id,
        formula_version="1",
        inputs=supplied,
        report=final,
        value=value,
    )
