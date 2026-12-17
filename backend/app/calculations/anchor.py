"""Anchor metrics from the investor rows of one allocation letter."""

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal, DecimalException, localcontext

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
from app.extraction.units import Unit

TOTAL = "anchor.total_shares"
INVESTOR = "anchor.investor_shares"
PRICE = "anchor.allocation_price"
AMOUNT = "anchor.letter_total_amount"
ANCHOR_INPUTS = (TOTAL, INVESTOR, PRICE, AMOUNT)
CONCENTRATION = "anchor.largest_allocation_pct"
ALLOCATION = "anchor.allocation_crore"
FORMULAS = {
    CONCENTRATION: "Largest investor shares / total anchor shares × 100",
    ALLOCATION: "Total anchor shares × allocation price / 10,000,000",
}


def _invalid(key: str, detail: str) -> ValidationIssue:
    return ValidationIssue(BlockingReason.INVALID_FACT, field_key=key, detail=detail)


def _validate(rows: list[CalculationInput], requirements: dict[str, Unit]) -> list[ValidationIssue]:
    report = validate_inputs(
        rows,
        [InputRequirement(k, unit) for k, unit in requirements.items()],
        denominator_keys=(TOTAL,),
    )
    issues = list(report.issues)
    documents = {r.document_id for r in rows}
    if len(documents) > 1 or None in documents:
        issues.append(_invalid(TOTAL, "All inputs must refer to the same anchor letter."))
    for key in requirements:
        if key != INVESTOR and sum(row.field_key == key for row in rows) > 1:
            issues.append(_invalid(key, "Multiple canonical values need review."))
    names: set[str] = set()
    for row in rows:
        key = row.field_key
        if key == INVESTOR:
            name = " ".join((row.entity or "").casefold().split())
            if not name or name in names:
                issues.append(_invalid(key, "Each investor must have a distinct name."))
            names.add(name)
        value = row.value
        if value is None or value <= 0:
            issues.append(_invalid(key, "All allocation inputs must be positive."))
        elif value.adjusted() >= 28:
            issues.append(_invalid(key, "Value exceeds the numeric storage range."))
        elif key in (TOTAL, INVESTOR) and value != value.to_integral_value():
            issues.append(_invalid(key, "Share counts must be whole numbers."))
    return issues


def calculate_anchor(
    inputs: Sequence[CalculationInput],
) -> tuple[CalculationResult, CalculationResult]:
    """Exclude category and scheme subtotals, which repeat the same shares."""
    rows = [r for r in inputs if r.field_key in ANCHOR_INPUTS]
    shares = {TOTAL: Unit.SHARES, INVESTOR: Unit.SHARES}
    counts = [r for r in rows if r.field_key in shares]
    counts_issues = _validate(counts, shares)
    money_issues = _validate(rows, {**shares, PRICE: Unit.INR_PER_SHARE, AMOUNT: Unit.INR_CRORE})
    pct = amount = None
    if not counts_issues:
        total = next(r.value for r in counts if r.field_key == TOTAL)
        investors = [r.value for r in counts if r.field_key == INVESTOR and r.value is not None]
        assert total is not None and investors
        with localcontext() as ctx:
            # Enough precision for the exact share sum and a final two-place ratio.
            ctx.prec = max(32, 2 * max(v.adjusted() for v in [total, *investors]) + 20)
            try:
                if sum(investors, Decimal(0)) != total:
                    counts_issues.append(
                        _invalid(TOTAL, "Investor shares do not match the letter total.")
                    )
                else:
                    pct = (max(investors) * 100 / total).quantize(Decimal("0.01"), ROUND_HALF_UP)
            except DecimalException:
                counts_issues.append(_invalid(TOTAL, "Share arithmetic is out of range."))
            if not counts_issues and not money_issues:
                price = next(r.value for r in rows if r.field_key == PRICE)
                printed = next(r.value for r in rows if r.field_key == AMOUNT)
                assert price is not None and printed is not None
                ctx.prec = max(
                    ctx.prec, len(total.as_tuple().digits) + len(price.as_tuple().digits) + 10
                )
                try:
                    raw = total * price / Decimal(10_000_000)
                    if raw != printed:
                        money_issues.append(
                            _invalid(AMOUNT, "Shares × price differs from the printed amount.")
                        )
                    else:
                        amount = raw.quantize(Decimal("0.01"), ROUND_HALF_UP)
                except DecimalException:
                    money_issues.append(_invalid(AMOUNT, "Allocation arithmetic is out of range."))
    return (
        build_result(
            metric_key=CONCENTRATION,
            formula_id=f"{CONCENTRATION}.v1",
            formula_version="1",
            inputs=counts,
            unit=Unit.PERCENT,
            value=pct,
            report=ValidationReport(tuple(counts_issues)),
        ),
        build_result(
            metric_key=ALLOCATION,
            formula_id=f"{ALLOCATION}.v1",
            formula_version="1",
            inputs=rows,
            unit=Unit.INR_CRORE,
            value=amount,
            report=ValidationReport(tuple(dict.fromkeys([*counts_issues, *money_issues]))),
        ),
    )
