"""Capital-market exposure headroom, from the figures one exposure deck prints.

The deck states the exposure in crore, the regulatory and internal limits as a percentage of net
worth, and the current utilisation as a percentage of net worth. Nothing else is needed:

    headroom (percentage points) = limit % - utilisation %
    headroom (crore)             = exposure x (limit % - utilisation %) / utilisation %

The crore form is the limit amount minus the exposure, with the net worth that the deck's own
exposure and utilisation imply (exposure / utilisation). No net worth is looked up or assumed.
A negative headroom is a real result (the limit is exceeded) and is flagged, never hidden.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal, DecimalException, localcontext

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
from app.extraction.units import Unit

TOTAL = "exposure.capital_market_total"
REGULATORY = "exposure.limit_regulatory_pct_networth"
INTERNAL = "exposure.limit_internal_pct_networth"
UTILISATION = "exposure.utilisation_pct_networth"
EXPOSURE_INPUTS = (TOTAL, REGULATORY, INTERNAL, UTILISATION)

HEADROOM_INTERNAL_PCT = "exposure.headroom_internal_pct"
HEADROOM_REGULATORY_PCT = "exposure.headroom_regulatory_pct"
HEADROOM_INTERNAL_CRORE = "exposure.headroom_internal_crore"
HEADROOM_REGULATORY_CRORE = "exposure.headroom_regulatory_crore"
EXPOSURE_METRICS = (
    HEADROOM_INTERNAL_PCT,
    HEADROOM_REGULATORY_PCT,
    HEADROOM_INTERNAL_CRORE,
    HEADROOM_REGULATORY_CRORE,
)

_HUNDRED = Decimal(100)
_QUANTUM = Decimal("0.01")


def _invalid(key: str, detail: str) -> ValidationIssue:
    return ValidationIssue(BlockingReason.INVALID_FACT, field_key=key, detail=detail)


def _validate(
    rows: list[CalculationInput], units: dict[str, Unit], *, denominator: bool
) -> list[ValidationIssue]:
    """Every input present once, in its unit, evidenced, from one document, and in range."""
    report = validate_inputs(
        rows,
        [InputRequirement(key, unit) for key, unit in units.items()],
        denominator_keys=(UTILISATION,) if denominator else (),
    )
    issues = list(report.issues)
    documents = {row.document_id for row in rows}
    if len(documents) > 1 or None in documents:
        issues.append(_invalid(TOTAL, "All exposure inputs must come from the same exposure deck."))
    for key in units:
        if sum(row.field_key == key for row in rows) > 1:
            issues.append(_invalid(key, "Multiple canonical values need review."))
    for row in rows:
        value = row.value
        if value is None:
            continue
        if row.field_key == TOTAL and value < 0:
            issues.append(_invalid(row.field_key, "Exposure cannot be negative."))
        elif row.field_key in (REGULATORY, INTERNAL) and not Decimal(0) < value <= _HUNDRED:
            issues.append(_invalid(row.field_key, "A limit must be above 0% and at most 100%."))
        elif row.field_key == UTILISATION and not Decimal(0) <= value <= _HUNDRED:
            issues.append(_invalid(row.field_key, "Utilisation must be between 0% and 100%."))
    return list(dict.fromkeys(issues))


def _value(rows: Sequence[CalculationInput], key: str) -> Decimal | None:
    return next((row.value for row in rows if row.field_key == key), None)


def _headroom(
    rows: list[CalculationInput],
    *,
    metric_key: str,
    limit_key: str,
    crore: bool,
) -> CalculationResult:
    units = {limit_key: Unit.PERCENT, UTILISATION: Unit.PERCENT}
    if crore:
        units[TOTAL] = Unit.INR_CRORE
    used = [row for row in rows if row.field_key in units]
    issues = _validate(used, units, denominator=crore)
    value: Decimal | None = None
    warnings: list[CalculationWarning] = []
    if not issues:
        limit, util = _value(used, limit_key), _value(used, UTILISATION)
        assert limit is not None and util is not None
        try:
            with localcontext() as ctx:
                ctx.prec = 40
                if crore:
                    total = _value(used, TOTAL)
                    assert total is not None
                    raw = total * (limit - util) / util
                else:
                    raw = limit - util
                value = raw.quantize(_QUANTUM, ROUND_HALF_UP)
        except DecimalException:
            issues.append(_invalid(limit_key, "Headroom arithmetic is out of range."))
        if value is not None and value < 0:
            warnings.append(CalculationWarning.LIMIT_EXCEEDED)
    return build_result(
        metric_key=metric_key,
        formula_id=f"{metric_key}.v1",
        formula_version="1",
        inputs=used,
        unit=Unit.INR_CRORE if crore else Unit.PERCENT,
        value=value,
        report=ValidationReport(tuple(issues)),
        warnings=warnings,
    )


def calculate_exposure(inputs: Sequence[CalculationInput]) -> tuple[CalculationResult, ...]:
    """The four headroom metrics: internal and regulatory, in percentage points and in crore."""
    rows = [row for row in inputs if row.field_key in EXPOSURE_INPUTS]
    return (
        _headroom(rows, metric_key=HEADROOM_INTERNAL_PCT, limit_key=INTERNAL, crore=False),
        _headroom(rows, metric_key=HEADROOM_REGULATORY_PCT, limit_key=REGULATORY, crore=False),
        _headroom(rows, metric_key=HEADROOM_INTERNAL_CRORE, limit_key=INTERNAL, crore=True),
        _headroom(rows, metric_key=HEADROOM_REGULATORY_CRORE, limit_key=REGULATORY, crore=True),
    )
