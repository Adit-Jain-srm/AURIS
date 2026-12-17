"""Deterministic share-capital and post-issue valuation calculations."""

from __future__ import annotations

from decimal import (
    MAX_PREC,
    ROUND_HALF_UP,
    Decimal,
    DecimalException,
    InvalidOperation,
    localcontext,
)
from typing import TypeGuard

from app.calculations.contracts import (
    ENGINE_VERSION,
    BlockingReason,
    CalculationInput,
    CalculationLineage,
    CalculationResult,
    CalculationStatus,
    InputRequirement,
)
from app.calculations.validation import (
    ValidationIssue,
    ValidationReport,
    build_result,
    validate_inputs,
)
from app.extraction.units import Unit, normalize

_SHARES = Unit.SHARES
_PRICE = Unit.INR_PER_SHARE
_CRORE = Unit.INR_CRORE
_QUANTUM = Decimal("0.01")
_MAX_ARITHMETIC_PRECISION = 1_000_000
_MAX_ARITHMETIC_EXPONENT = 1_000_000
_PRE_KEY = "capital.pre_offer_shares"
_FRESH_KEY = "issue.fresh_issue_shares"
_POST_KEY = "capital.post_offer_shares"
_LOW_KEY = "issue.price_band_low"
_HIGH_KEY = "issue.price_band_high"


def calculate_post_issue_shares(
    pre_offer_shares: CalculationInput | None,
    fresh_issue_shares: CalculationInput | None,
    post_offer_shares: CalculationInput | None,
) -> CalculationResult:
    """Calculate and reconcile post-issue shares without adding OFS shares."""
    supplied = tuple(
        item
        for item in (pre_offer_shares, fresh_issue_shares, post_offer_shares)
        if item is not None
    )
    expected = (
        (pre_offer_shares, _PRE_KEY),
        (fresh_issue_shares, _FRESH_KEY),
        (post_offer_shares, _POST_KEY),
    )
    report = validate_inputs(
        supplied,
        [InputRequirement(key, _SHARES) for _, key in expected],
        require_same_entity=True,
    )
    issues = [issue for issue in report.issues if issue.reason != BlockingReason.MISSING_INPUT]
    for item, key in expected:
        if item is None or item.value is None:
            _append_unique(
                issues,
                _issue(
                    BlockingReason.MISSING_INPUT,
                    item,
                    field_key=key,
                    expected_value=f"{key} value",
                    detail=f"required share input {key} is missing",
                ),
            )
        elif item.field_key != key:
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    item,
                    field_key=key,
                    expected_value=key,
                    detail=f"expected canonical field key {key}",
                ),
            )
        if item is not None and _is_finite(item.value) and item.value < Decimal(0):
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    item,
                    field_key=key,
                    expected_value="non-negative",
                    detail="share counts cannot be negative",
                ),
            )

    calculated: Decimal | None = None
    if (
        pre_offer_shares is not None
        and fresh_issue_shares is not None
        and _is_finite(pre_offer_shares.value)
        and _is_finite(fresh_issue_shares.value)
        and pre_offer_shares.value >= Decimal(0)
        and fresh_issue_shares.value >= Decimal(0)
    ):
        try:
            calculated = _exact_add(pre_offer_shares.value, fresh_issue_shares.value)
        except DecimalException as exc:
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    pre_offer_shares,
                    field_key=_PRE_KEY,
                    detail=f"share addition failed: {type(exc).__name__}",
                ),
            )
        if (
            calculated is not None
            and post_offer_shares is not None
            and _is_finite(post_offer_shares.value)
            and calculated != post_offer_shares.value
        ):
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    post_offer_shares,
                    field_key=_POST_KEY,
                    expected_value=calculated,
                    actual_value=post_offer_shares.value,
                    detail=(
                        "calculated post-issue shares do not match the extracted "
                        "post-offer share count"
                    ),
                ),
            )

    final_report = ValidationReport(tuple(sorted(issues, key=_issue_sort_key)))
    if not final_report.valid:
        return build_result(
            metric_key="capital.post_issue_shares",
            unit=_SHARES,
            formula_id="capital.post_issue_shares.v1",
            formula_version="1",
            inputs=supplied,
            report=final_report,
        )

    assert calculated is not None
    return build_result(
        metric_key="capital.post_issue_shares",
        unit=_SHARES,
        formula_id="capital.post_issue_shares.v1",
        formula_version="1",
        inputs=supplied,
        report=final_report,
        value=calculated,
    )


def calculate_free_float(
    pre: CalculationInput | None,
    fresh: CalculationInput | None,
    post: CalculationInput | None,
    public: CalculationInput | None,
) -> CalculationResult:
    """Use only explicitly reported eligible post-issue shares, after exclusions."""
    return _holding_percentage(
        "holding.free_float_pct",
        pre,
        fresh,
        post,
        (("holding.free_float_shares", public),),
    )


def calculate_bank_holding(
    pre: CalculationInput | None,
    fresh: CalculationInput | None,
    post: CalculationInput | None,
    existing: CalculationInput | None,
    proposed: CalculationInput | None,
) -> CalculationResult:
    """Proposed bank position on a post-issue share basis, without a policy verdict."""
    return _holding_percentage(
        "holding.bank_post_issue_pct",
        pre,
        fresh,
        post,
        (
            ("holding.bank_existing_shares", existing),
            ("holding.bank_proposed_allotment_shares", proposed),
        ),
    )


def _holding_percentage(
    key: str,
    pre: CalculationInput | None,
    fresh: CalculationInput | None,
    post: CalculationInput | None,
    components: tuple[tuple[str, CalculationInput | None], ...],
) -> CalculationResult:
    ledger = calculate_post_issue_shares(pre, fresh, post)
    parts = tuple(item for _, item in components if item is not None)
    supplied = tuple(item for item in (pre, fresh, post, *parts) if item is not None)
    checks = validate_inputs(
        supplied,
        [InputRequirement(name, _SHARES) for name, _ in components],
        require_same_entity=True,
        denominator_keys=(_POST_KEY,),
    )
    issues = list(ledger.validation_issues)
    for issue in checks.issues:
        _append_unique(issues, issue)
    for name, item in components:
        if item is not None and item.field_key != name:
            issues.append(
                _issue(
                    BlockingReason.INVALID_FACT,
                    item,
                    field_key=name,
                    expected_value=name,
                    detail=f"expected {name}",
                )
            )
    for item in supplied:
        if _is_finite(item.value) and (
            item.value < 0 or item.value != item.value.to_integral_value()
        ):
            issues.append(
                _issue(
                    BlockingReason.INVALID_FACT,
                    item,
                    field_key=item.field_key,
                    detail="holding calculations require non-negative whole shares",
                )
            )

    value = None
    if not issues:
        assert ledger.value is not None and ledger.value > 0
        try:
            held = Decimal(0)
            for part in parts:
                assert part.value is not None
                held = _exact_add(held, part.value)
            if held > ledger.value:
                issues.append(
                    ValidationIssue(
                        BlockingReason.INVALID_FACT,
                        field_key=key,
                        actual_value=held,
                        expected_value=ledger.value,
                        detail="holding exceeds post-issue shares",
                    )
                )
            else:
                with localcontext() as ctx:
                    ctx.prec = max(
                        28, len(held.as_tuple().digits) + len(ledger.value.as_tuple().digits) + 16
                    )
                    value = (held * 100 / ledger.value).quantize(_QUANTUM, rounding=ROUND_HALF_UP)
        except DecimalException as exc:
            issues.append(
                ValidationIssue(
                    BlockingReason.INVALID_FACT,
                    field_key=key,
                    detail=f"holding arithmetic failed: {type(exc).__name__}",
                )
            )
    return build_result(
        metric_key=key,
        formula_id=f"{key}.v1",
        formula_version="1",
        unit=Unit.PERCENT,
        inputs=supplied,
        value=value,
        report=ValidationReport(tuple(sorted(issues, key=_issue_sort_key))),
    )


def calculate_post_issue_market_cap_floor(
    pre_offer_shares: CalculationInput | None,
    fresh_issue_shares: CalculationInput | None,
    post_offer_shares: CalculationInput | None,
    price_floor: CalculationInput | None,
    price_cap: CalculationInput | None,
) -> CalculationResult:
    """Calculate post-issue market capitalisation at the price-band floor."""
    return _calculate_market_cap(
        pre_offer_shares,
        fresh_issue_shares,
        post_offer_shares,
        price_floor,
        price_cap,
        price_key=_LOW_KEY,
        metric_key="valuation.post_issue_market_cap_floor",
        formula_id="valuation.post_issue_market_cap_floor.v1",
    )


def calculate_post_issue_market_cap_cap(
    pre_offer_shares: CalculationInput | None,
    fresh_issue_shares: CalculationInput | None,
    post_offer_shares: CalculationInput | None,
    price_floor: CalculationInput | None,
    price_cap: CalculationInput | None,
) -> CalculationResult:
    """Calculate post-issue market capitalisation at the price-band cap."""
    return _calculate_market_cap(
        pre_offer_shares,
        fresh_issue_shares,
        post_offer_shares,
        price_floor,
        price_cap,
        price_key=_HIGH_KEY,
        metric_key="valuation.post_issue_market_cap_cap",
        formula_id="valuation.post_issue_market_cap_cap.v1",
    )


def price_band_issues(
    price_floor: CalculationInput | None, price_cap: CalculationInput | None
) -> list[ValidationIssue]:
    """Check the full quoted band for market cap and diluted P/E."""
    supplied_prices = tuple(item for item in (price_floor, price_cap) if item is not None)
    price_report = validate_inputs(
        supplied_prices,
        [InputRequirement(_LOW_KEY, _PRICE), InputRequirement(_HIGH_KEY, _PRICE)],
        require_same_entity=True,
    )
    issues: list[ValidationIssue] = []
    issues.extend(
        issue for issue in price_report.issues if issue.reason != BlockingReason.MISSING_INPUT
    )
    for item, key in ((price_floor, _LOW_KEY), (price_cap, _HIGH_KEY)):
        if item is None or item.value is None:
            _append_unique(
                issues,
                _issue(
                    BlockingReason.MISSING_INPUT,
                    item,
                    field_key=key,
                    expected_value=f"{key} value",
                    detail=f"required price input {key} is missing",
                ),
            )
        elif item.field_key != key:
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    item,
                    field_key=key,
                    expected_value=key,
                    detail=f"expected canonical field key {key}",
                ),
            )
        if item is not None and _is_finite(item.value) and item.value <= Decimal(0):
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    item,
                    field_key=key,
                    expected_value="positive",
                    detail="price-band values must be positive",
                ),
            )

    if (
        price_floor is not None
        and price_cap is not None
        and _is_finite(price_floor.value)
        and _is_finite(price_cap.value)
        and price_floor.value >= price_cap.value
    ):
        _append_unique(
            issues,
            _issue(
                BlockingReason.INVALID_FACT,
                price_floor,
                field_key=_LOW_KEY,
                expected_value="less than price_band_high",
                actual_value=price_floor.value,
                detail="price-band floor must be strictly less than the cap",
            ),
        )

    return issues


def _calculate_market_cap(
    pre_offer_shares: CalculationInput | None,
    fresh_issue_shares: CalculationInput | None,
    post_offer_shares: CalculationInput | None,
    price_floor: CalculationInput | None,
    price_cap: CalculationInput | None,
    *,
    price_key: str,
    metric_key: str,
    formula_id: str,
) -> CalculationResult:
    share_result = calculate_post_issue_shares(
        pre_offer_shares, fresh_issue_shares, post_offer_shares
    )
    issues = list(share_result.validation_issues)
    issues.extend(price_band_issues(price_floor, price_cap))
    all_inputs = tuple(
        item
        for item in (
            pre_offer_shares,
            fresh_issue_shares,
            post_offer_shares,
            price_floor,
            price_cap,
        )
        if item is not None
    )
    for issue in validate_inputs(all_inputs, require_same_entity=True).issues:
        _append_unique(issues, issue)

    if share_result.status == CalculationStatus.COMPUTED and (
        share_result.value is None or share_result.value <= Decimal(0)
    ):
        _append_unique(
            issues,
            _issue(
                BlockingReason.INVALID_FACT,
                post_offer_shares,
                field_key=_POST_KEY,
                expected_value="positive",
                actual_value=share_result.value,
                detail="post-issue shares must be positive for market capitalisation",
            ),
        )

    final_report = ValidationReport(tuple(sorted(issues, key=_issue_sort_key)))
    value: Decimal | None = None
    if final_report.valid:
        assert share_result.value is not None
        price = price_floor if price_key == _LOW_KEY else price_cap
        assert price is not None and price.value is not None
        try:
            value = _market_cap(share_result.value, price.value)
        except DecimalException as exc:
            _append_unique(
                issues,
                _issue(
                    BlockingReason.INVALID_FACT,
                    price,
                    field_key=price_key,
                    actual_value=price.value,
                    detail=f"market-cap arithmetic failed: {type(exc).__name__}",
                ),
            )
            final_report = ValidationReport(tuple(sorted(issues, key=_issue_sort_key)))
    if not final_report.valid:
        return _blocked_result(
            metric_key=metric_key,
            formula_id=formula_id,
            inputs=all_inputs,
            report=final_report,
        )

    assert value is not None
    return _computed_result(
        metric_key=metric_key,
        formula_id=formula_id,
        inputs=all_inputs,
        value=value,
    )


def _exact_add(left: Decimal, right: Decimal) -> Decimal:
    """Add finite Decimals without rounding significant digits."""
    left_exponent = int(left.as_tuple().exponent)
    right_exponent = int(right.as_tuple().exponent)
    max_adjusted = max(left.adjusted(), right.adjusted())
    min_exponent = min(left_exponent, right_exponent)
    precision = max(
        28,
        max_adjusted - min_exponent + 2,
    )
    if (
        precision > _MAX_ARITHMETIC_PRECISION
        or precision > MAX_PREC
        or max(
            abs(left.adjusted()),
            abs(right.adjusted()),
            abs(left_exponent),
            abs(right_exponent),
        )
        > _MAX_ARITHMETIC_EXPONENT
    ):
        raise InvalidOperation("share addition exceeds supported arithmetic bounds")
    with localcontext() as context:
        context.prec = precision
        context.Emax = _MAX_ARITHMETIC_EXPONENT
        context.Emin = -_MAX_ARITHMETIC_EXPONENT
        result = left + right
    if (
        not result.is_finite()
        or max(abs(result.adjusted()), abs(int(result.as_tuple().exponent)))
        > _MAX_ARITHMETIC_EXPONENT
    ):
        raise InvalidOperation("share addition result exceeds supported arithmetic bounds")
    return result


def _market_cap(shares: Decimal, price: Decimal) -> Decimal:
    precision = max(28, len(shares.as_tuple().digits) + len(price.as_tuple().digits) + 20)
    with localcontext() as context:
        context.prec = precision
        value, unit = normalize(shares * price, Unit.INR)
        assert unit == _CRORE
        if not value.is_finite():
            raise InvalidOperation("normalized market capitalization is not finite")
        return value.quantize(_QUANTUM, rounding=ROUND_HALF_UP)


def _blocked_result(
    *,
    metric_key: str,
    formula_id: str,
    inputs: tuple[CalculationInput, ...],
    report: ValidationReport,
) -> CalculationResult:
    lineage = tuple(
        CalculationLineage.from_input(item) for item in sorted(inputs, key=_input_sort_key)
    )
    return CalculationResult(
        metric_key=metric_key,
        value=None,
        unit=_CRORE,
        formula_id=formula_id,
        formula_version="1",
        engine_version=ENGINE_VERSION,
        status=CalculationStatus.BLOCKED,
        inputs=lineage,
        blocking_reasons=report.reasons,
        validation_issues=report.issues,
    )


def _computed_result(
    *, metric_key: str, formula_id: str, inputs: tuple[CalculationInput, ...], value: Decimal
) -> CalculationResult:
    lineage = tuple(
        CalculationLineage.from_input(item) for item in sorted(inputs, key=_input_sort_key)
    )
    return CalculationResult(
        metric_key=metric_key,
        value=value,
        unit=_CRORE,
        formula_id=formula_id,
        formula_version="1",
        engine_version=ENGINE_VERSION,
        status=CalculationStatus.COMPUTED,
        inputs=lineage,
    )


def _issue(
    reason: BlockingReason,
    item: CalculationInput | None = None,
    *,
    field_key: str | None = None,
    expected_value: Decimal | str | None = None,
    actual_value: Decimal | str | None = None,
    detail: str | None = None,
) -> ValidationIssue:
    return ValidationIssue(
        reason=reason,
        field_key=field_key or (item.field_key if item is not None else None),
        expected_value=expected_value,
        actual_value=actual_value if actual_value is not None else (item.value if item else None),
        actual_unit=item.unit if item is not None else None,
        actual_period=item.period
        if item is not None and item.period is not None
        else (item.period_label if item is not None else None),
        detail=detail,
    )


def _append_unique(issues: list[ValidationIssue], issue: ValidationIssue) -> None:
    if issue not in issues:
        issues.append(issue)


def _is_finite(value: Decimal | None) -> TypeGuard[Decimal]:
    return isinstance(value, Decimal) and value.is_finite()


def _input_sort_key(item: CalculationInput) -> tuple[str, str, str, str]:
    return (
        item.field_key,
        item.period.label if item.period else "",
        item.entity or "",
        str(item.field_id),
    )


def _issue_sort_key(issue: ValidationIssue) -> tuple[str, str, str, str]:
    return (
        issue.field_key or "",
        issue.reason.value,
        str(issue.actual_period or ""),
        str(issue.actual_value or ""),
    )
