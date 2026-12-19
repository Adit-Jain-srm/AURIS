from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.calculations import (
    BlockingReason,
    CalculationInput,
    CalculationResult,
    CalculationStatus,
    CalculationWarning,
    InputRequirement,
    ValidationIssue,
    build_result,
    calculate_debt_to_equity,
    calculate_ebitda_margin,
    calculate_pat_growth,
    calculate_pat_margin,
    calculate_post_issue_market_cap_cap,
    calculate_post_issue_market_cap_floor,
    calculate_post_issue_shares,
    calculate_revenue_growth,
    calculate_roe,
    validate_inputs,
)
from app.extraction.periods import Period, as_at, fiscal_year, stub_period
from app.extraction.units import Unit
from app.models import ExtractedField, ExtractionMethod, FieldRole, ValidationStatus


def item(
    key: str = "fin.pat",
    value: str = "10.00",
    *,
    unit: Unit | None = Unit.INR_CRORE,
    period=None,
    basis: str | None = "consolidated_restated",
    entity: str | None = None,
    evidence: str | None = "ev_1",
    role: FieldRole = FieldRole.CANONICAL,
    status: ValidationStatus = ValidationStatus.VALID,
    original_value: Decimal | None = None,
    original_unit: str | None = None,
    period_label: str | None = None,
    period_valid: bool = True,
) -> CalculationInput:
    return CalculationInput(
        field_id=uuid.uuid4(),
        field_key=key,
        value=Decimal(value) if value is not None else None,
        unit=unit,
        period=period,
        accounting_basis=basis,
        entity=entity,
        evidence_id=evidence,
        role=role,
        validation_status=status,
        original_value=original_value,
        original_unit=original_unit,
        period_label=period_label,
        period_valid=period_valid,
    )


def test_inputs_and_results_are_decimal_and_lineage_is_retained() -> None:
    source = item()
    report = validate_inputs([source], [InputRequirement("fin.pat", Unit.INR_CRORE)])
    result = build_result(
        metric_key="financial.test",
        unit=Unit.INR_CRORE,
        formula_id="financial.test.v1",
        formula_version="1",
        inputs=[source],
        report=report,
        value=Decimal("10.00"),
    )

    assert report.valid
    assert isinstance(source.value, Decimal)
    assert isinstance(result.value, Decimal)
    assert result.inputs[0].field_id == source.field_id
    assert result.inputs[0].field_key == source.field_key
    assert result.inputs[0].evidence_id == source.evidence_id
    assert result.formula_id == "financial.test.v1"


def test_computed_result_requires_a_decimal_value() -> None:
    with pytest.raises(ValueError, match="finite Decimal value"):
        CalculationResult(
            metric_key="financial.test",
            value=None,
            unit=Unit.INR_CRORE,
            formula_id="financial.test.v1",
            formula_version="1",
            engine_version="test",
            status=CalculationStatus.COMPUTED,
            inputs=(),
        )


@pytest.mark.parametrize(
    "status",
    [CalculationStatus.BLOCKED, CalculationStatus.CONDITIONAL, CalculationStatus.MANUAL_REVIEW],
)
def test_non_computed_result_statuses_allow_missing_value(status: CalculationStatus) -> None:
    result = CalculationResult(
        metric_key="financial.test",
        value=None,
        unit=Unit.INR_CRORE,
        formula_id="financial.test.v1",
        formula_version="1",
        engine_version="test",
        status=status,
        inputs=(),
        blocking_reasons=(BlockingReason.INVALID_FACT,)
        if status == CalculationStatus.BLOCKED
        else (),
    )

    assert result.status == status


def test_input_adapts_canonical_extracted_field_without_losing_lineage() -> None:
    field_id = uuid.uuid4()
    document_id = uuid.uuid4()
    field = ExtractedField(
        id=field_id,
        run_id=uuid.uuid4(),
        document_id=document_id,
        field_key="fin.pat",
        role=FieldRole.CANONICAL,
        raw_value="10.00",
        value_decimal=Decimal("10.00"),
        normalized_unit=Unit.INR_CRORE.value,
        period="FY2026",
        period_end=date(2026, 3, 31),
        period_months=12,
        accounting_basis="consolidated_restated",
        entity="Issuer A",
        evidence_id="evidence-1",
        method=ExtractionMethod.MANUAL,
        validation_status=ValidationStatus.VALID,
    )

    adapted = CalculationInput.from_extracted_field(field)

    assert adapted.field_id == field_id
    assert adapted.document_id == document_id
    assert adapted.value == Decimal("10.00")
    assert adapted.unit == Unit.INR_CRORE
    assert adapted.period == Period("FY", date(2026, 3, 31), 12)
    assert adapted.period.start is None
    assert adapted.accounting_basis == "consolidated_restated"
    assert adapted.entity == "Issuer A"
    assert adapted.evidence_id == "evidence-1"


@pytest.mark.parametrize(
    ("label", "period_end", "period_months", "expected"),
    [
        ("FY2026", date(2026, 3, 31), 12, Period("FY", date(2026, 3, 31), 12)),
        ("3M_to_2025-06-30", date(2025, 6, 30), 3, stub_period(date(2025, 6, 30))),
        ("AS_AT_2026-03-31", date(2026, 3, 31), None, as_at(date(2026, 3, 31))),
    ],
)
def test_supported_extracted_period_labels_are_converted(
    label: str, period_end: date, period_months: int | None, expected
) -> None:
    field = ExtractedField(
        id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        field_key="fin.pat",
        raw_value="10.00",
        value_decimal=Decimal("10.00"),
        normalized_unit=Unit.INR_CRORE.value,
        period=label,
        period_end=period_end,
        period_months=period_months,
        evidence_id="evidence-1",
        method=ExtractionMethod.MANUAL,
        role=FieldRole.CANONICAL,
        validation_status=ValidationStatus.VALID,
    )

    adapted = CalculationInput.from_extracted_field(field)

    assert adapted.period == expected
    assert adapted.period_valid


def test_extracted_field_start_date_is_preserved_in_calculation_input() -> None:
    field = ExtractedField(
        id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        field_key="fin.pat",
        role=FieldRole.CANONICAL,
        raw_value="10.00",
        value_decimal=Decimal("10.00"),
        normalized_unit=Unit.INR_CRORE.value,
        period="FY2026",
        period_start=date(2025, 4, 1),
        period_end=date(2026, 3, 31),
        period_months=12,
        accounting_basis="consolidated_restated",
        evidence_id="evidence-1",
        method=ExtractionMethod.MANUAL,
        validation_status=ValidationStatus.VALID,
    )

    adapted = CalculationInput.from_extracted_field(field)

    assert adapted.period == Period("FY", date(2026, 3, 31), 12, date(2025, 4, 1))
    assert adapted.period.start == date(2025, 4, 1)
    assert adapted.period_valid


def test_unsupported_extracted_period_label_is_blocked() -> None:
    field = ExtractedField(
        id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        field_key="fin.pat",
        raw_value="10.00",
        value_decimal=Decimal("10.00"),
        normalized_unit=Unit.INR_CRORE.value,
        period="quarterly",
        period_end=date(2025, 6, 30),
        period_months=3,
        evidence_id="evidence-1",
        method=ExtractionMethod.MANUAL,
        role=FieldRole.CANONICAL,
        validation_status=ValidationStatus.VALID,
    )

    adapted = CalculationInput.from_extracted_field(field)
    report = validate_inputs([adapted])

    assert adapted.period is None
    assert not adapted.period_valid
    assert BlockingReason.PERIOD_INCOMPATIBLE in report.reasons
    issue = next(
        issue for issue in report.issues if issue.reason == BlockingReason.PERIOD_INCOMPATIBLE
    )
    assert issue.field_key == "fin.pat"
    assert issue.actual_period == "quarterly"


def test_missing_mandatory_input_is_machine_readable() -> None:
    report = validate_inputs([], [InputRequirement("fin.pat", Unit.INR_CRORE)])

    assert report.reasons == (BlockingReason.MISSING_INPUT,)


@pytest.mark.parametrize(
    "source",
    [
        item(status=ValidationStatus.NEEDS_REVIEW),
        item(status=ValidationStatus.PLACEHOLDER, value=None),
        item(evidence=None),
        item(unit=None),
    ],
)
def test_unusable_facts_are_blocked(source: CalculationInput) -> None:
    report = validate_inputs([source], [InputRequirement("fin.pat", Unit.INR_CRORE)])

    assert not report.valid
    assert any(
        reason in report.reasons
        for reason in (
            BlockingReason.INVALID_FACT,
            BlockingReason.MISSING_EVIDENCE,
            BlockingReason.UNIT_INCOMPATIBLE,
        )
    )


def test_non_canonical_fact_is_blocked() -> None:
    report = validate_inputs([item(role=FieldRole.CANDIDATE)])

    assert report.reasons == (BlockingReason.INVALID_FACT,)


def test_incompatible_unit_is_blocked() -> None:
    report = validate_inputs(
        [item(unit=Unit.PERCENT)], [InputRequirement("fin.pat", Unit.INR_CRORE)]
    )

    assert report.reasons == (BlockingReason.UNIT_INCOMPATIBLE,)


def test_validation_issue_identifies_unit_mismatch() -> None:
    report = validate_inputs(
        [item(unit=Unit.PERCENT)], [InputRequirement("fin.pat", Unit.INR_CRORE)]
    )

    issue = next(
        issue for issue in report.issues if issue.reason == BlockingReason.UNIT_INCOMPATIBLE
    )
    assert issue.field_key == "fin.pat"
    assert issue.expected_unit == Unit.INR_CRORE
    assert issue.actual_unit == Unit.PERCENT
    assert issue.actual_value == Decimal("10.00")


def test_period_mismatch_is_blocked() -> None:
    report = validate_inputs(
        [
            item(key="fin.pat", period=fiscal_year(2025)),
            item(key="fin.revenue_from_operations", period=as_at(fiscal_year(2025).end)),
        ],
        require_same_period=True,
    )

    assert report.reasons == (BlockingReason.PERIOD_INCOMPATIBLE,)
    issue = next(
        issue for issue in report.issues if issue.reason == BlockingReason.PERIOD_INCOMPATIBLE
    )
    assert issue.field_key == "fin.revenue_from_operations"
    assert issue.expected_period == fiscal_year(2025)
    assert issue.actual_period == as_at(fiscal_year(2025).end)


def test_matching_periods_are_accepted() -> None:
    report = validate_inputs(
        [
            item(key="fin.pat", period=fiscal_year(2025)),
            item(key="fin.revenue_from_operations", period=fiscal_year(2025)),
        ],
        require_same_period=True,
    )

    assert report.valid


def test_matching_period_lengths_are_accepted() -> None:
    report = validate_inputs(
        [
            item(key="fin.pat", period=fiscal_year(2025)),
            item(key="fin.revenue_from_operations", period=fiscal_year(2026)),
        ],
        require_same_period_length=True,
    )

    assert report.valid


def test_mismatched_period_lengths_are_blocked() -> None:
    report = validate_inputs(
        [
            item(key="fin.pat", period=fiscal_year(2025)),
            item(
                key="fin.revenue_from_operations",
                period=stub_period(date(2025, 6, 30)),
            ),
        ],
        require_same_period_length=True,
    )

    assert report.reasons == (BlockingReason.PERIOD_INCOMPATIBLE,)


def test_required_period_is_blocked_when_missing() -> None:
    report = validate_inputs(
        [item(period=None)], [InputRequirement("fin.pat", require_period=True)]
    )

    assert report.reasons == (BlockingReason.PERIOD_INCOMPATIBLE,)


def test_accounting_basis_mismatch_is_blocked() -> None:
    report = validate_inputs(
        [item(basis="standalone"), item(key="fin.revenue_from_operations", basis="consolidated")]
    )

    assert report.reasons == (BlockingReason.ACCOUNTING_BASIS_MISMATCH,)


def test_entity_mismatch_is_blocked() -> None:
    report = validate_inputs(
        [item(entity="Issuer A"), item(key="fin.revenue_from_operations", entity="Issuer B")],
        require_same_entity=True,
    )

    assert report.reasons == (BlockingReason.ENTITY_MISMATCH,)


@pytest.mark.parametrize(
    ("value", "reason"),
    [("0", BlockingReason.ZERO_DENOMINATOR), ("-1", BlockingReason.NEGATIVE_DENOMINATOR)],
)
def test_invalid_denominator_is_blocked(value: str, reason: BlockingReason) -> None:
    report = validate_inputs(
        [item(key="fin.revenue_from_operations", value=value)],
        denominator_keys=["fin.revenue_from_operations"],
    )

    assert report.reasons == (reason,)


def test_validation_is_independent_of_input_order() -> None:
    inputs = [
        item(key="fin.revenue_from_operations", basis="standalone"),
        item(key="fin.pat", basis="consolidated", evidence=None),
    ]

    first = validate_inputs(inputs)
    second = validate_inputs(reversed(inputs))

    assert first == second


def test_invalid_inputs_cannot_produce_successful_result() -> None:
    source = item(evidence=None)
    report = validate_inputs([source])
    result = build_result(
        metric_key="financial.test",
        unit=Unit.INR_CRORE,
        formula_id="financial.test.v1",
        formula_version="1",
        inputs=[source],
        report=report,
        value=Decimal("999.00"),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert result.value is None
    assert BlockingReason.MISSING_EVIDENCE in result.blocking_reasons


@pytest.mark.parametrize("value", ["NaN", "sNaN", "Infinity", "-Infinity"])
def test_calculation_input_rejects_non_finite_values(value: str) -> None:
    with pytest.raises(ValueError, match="finite"):
        item(value=value)


@pytest.mark.parametrize("value", ["NaN", "sNaN", "Infinity", "-Infinity"])
def test_calculation_input_rejects_non_finite_original_values(value: str) -> None:
    with pytest.raises(ValueError, match="finite"):
        item(original_value=Decimal(value), original_unit=Unit.INR_MILLION.value)


def test_blocked_result_requires_a_blocking_reason() -> None:
    with pytest.raises(ValueError, match="blocking reason"):
        CalculationResult(
            metric_key="financial.test",
            value=None,
            unit=Unit.PERCENT,
            formula_id="financial.test.v1",
            formula_version="1",
            engine_version="test",
            status=CalculationStatus.BLOCKED,
            inputs=(),
        )


def test_blocked_result_rejects_a_non_null_value() -> None:
    with pytest.raises(ValueError, match="blocked results cannot contain a value"):
        CalculationResult(
            metric_key="financial.test",
            value=Decimal("1.00"),
            unit=Unit.PERCENT,
            formula_id="financial.test.v1",
            formula_version="1",
            engine_version="test",
            status=CalculationStatus.BLOCKED,
            inputs=(),
            blocking_reasons=(BlockingReason.INVALID_FACT,),
        )


def unsafe_value_item(value: str, *, original_value: Decimal | None = None) -> CalculationInput:
    source = item(key="fin.revenue_from_operations", value="10", period=fiscal_year(2025))
    object.__setattr__(source, "value", Decimal(value))
    if original_value is not None:
        object.__setattr__(source, "original_value", original_value)
    return source


@pytest.mark.parametrize("value", ["NaN", "sNaN", "Infinity", "-Infinity"])
def test_non_finite_growth_input_returns_structured_blocked_result(value: str) -> None:
    result = calculate_revenue_growth(
        unsafe_value_item(value),
        item(
            key="fin.revenue_from_operations",
            value="10",
            period=fiscal_year(2024),
        ),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert result.value is None
    assert BlockingReason.INVALID_FACT in result.blocking_reasons
    assert all(issue.detail for issue in result.validation_issues)


def test_non_finite_original_value_returns_structured_blocked_result() -> None:
    result = calculate_revenue_growth(
        unsafe_value_item("20", original_value=Decimal("NaN")),
        item(
            key="fin.revenue_from_operations",
            value="10",
            period=fiscal_year(2024),
        ),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.INVALID_FACT in result.blocking_reasons


def test_validation_issues_about_nan_are_equal_on_every_python_version() -> None:
    # Python 3.13 changed dataclass equality to compare field by field, and NaN != NaN.
    # Two reports of the same NaN problem must still count as one.
    first = ValidationIssue(BlockingReason.INVALID_FACT, field_key="k", actual_value=Decimal("NaN"))
    second = ValidationIssue(
        BlockingReason.INVALID_FACT, field_key="k", actual_value=Decimal("NaN")
    )
    assert first == second and hash(first) == hash(second)
    assert len({first, second}) == 1 and [first].count(second) == 1
    other = ValidationIssue(BlockingReason.INVALID_FACT, field_key="k", actual_value=Decimal("1"))
    assert first != other
    assert first != ValidationIssue(
        BlockingReason.INVALID_FACT, field_key="k", actual_value=Decimal("-NaN")
    )


def test_non_finite_original_value_produces_one_validation_issue() -> None:
    result = calculate_revenue_growth(
        unsafe_value_item("20", original_value=Decimal("NaN")),
        item(
            key="fin.revenue_from_operations",
            value="10",
            period=fiscal_year(2024),
        ),
    )

    invalid_original = [
        issue
        for issue in result.validation_issues
        if issue.reason == BlockingReason.INVALID_FACT
        and isinstance(issue.actual_value, Decimal)
        and issue.actual_value.is_nan()
    ]
    assert len(invalid_original) == 1
    assert invalid_original[0].field_key == "fin.revenue_from_operations"
    assert invalid_original[0].detail == "original calculation value must be a finite Decimal"


def growth_item(
    key: str,
    value: str,
    period,
    *,
    unit: Unit = Unit.INR_CRORE,
    basis: str | None = "consolidated_restated",
    entity: str | None = None,
    evidence: str | None = "ev_growth",
    period_label: str | None = None,
    period_valid: bool = True,
) -> CalculationInput:
    return CalculationInput(
        field_id=uuid.uuid4(),
        field_key=key,
        value=Decimal(value),
        unit=unit,
        period=period,
        accounting_basis=basis,
        entity=entity,
        evidence_id=evidence,
        role=FieldRole.CANONICAL,
        validation_status=ValidationStatus.VALID,
        period_label=period_label,
        period_valid=period_valid,
    )


@pytest.mark.parametrize(
    ("calculator", "key", "formula_id"),
    [
        (
            calculate_revenue_growth,
            "fin.revenue_from_operations",
            "financial.revenue_growth.v1",
        ),
        (calculate_pat_growth, "fin.pat", "financial.pat_growth.v1"),
    ],
)
@pytest.mark.parametrize(
    ("current", "previous", "expected"),
    [("150", "100", "50.00"), ("50", "100", "-50.00"), ("100", "100", "0.00")],
)
def test_growth_metrics_compute_expected_values(
    calculator, key: str, formula_id: str, current: str, previous: str, expected: str
) -> None:
    result = calculator(
        growth_item(key, current, fiscal_year(2026)),
        growth_item(key, previous, fiscal_year(2025)),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal(expected)
    assert result.unit == Unit.PERCENT
    assert result.formula_id == formula_id


@pytest.mark.parametrize("calculator", [calculate_revenue_growth, calculate_pat_growth])
def test_growth_zero_current_fractional_large_and_small_values(calculator) -> None:
    key = "fin.pat" if calculator is calculate_pat_growth else "fin.revenue_from_operations"
    zero = calculator(
        growth_item(key, "0", fiscal_year(2026)),
        growth_item(key, "100", fiscal_year(2025)),
    )
    fractional = calculator(
        growth_item(key, "1.5", fiscal_year(2026)),
        growth_item(key, "1", fiscal_year(2025)),
    )
    large = calculator(
        growth_item(key, "200000000000000000000", fiscal_year(2026)),
        growth_item(key, "100000000000000000000", fiscal_year(2025)),
    )
    small = calculator(
        growth_item(key, "0.00000000000000000002", fiscal_year(2026)),
        growth_item(key, "0.00000000000000000001", fiscal_year(2025)),
    )

    assert zero.value == Decimal("-100.00")
    assert fractional.value == Decimal("50.00")
    assert large.value == Decimal("100.00")
    assert small.value == Decimal("100.00")


def test_growth_rounds_only_final_result_half_up() -> None:
    result = calculate_pat_growth(
        growth_item("fin.pat", "2.0201", fiscal_year(2026)),
        growth_item("fin.pat", "2", fiscal_year(2025)),
    )

    assert result.value == Decimal("1.01")
    assert result.value.as_tuple().exponent == -2


def test_pat_growth_sign_rules() -> None:
    current_loss = calculate_pat_growth(
        growth_item("fin.pat", "-10", fiscal_year(2026)),
        growth_item("fin.pat", "20", fiscal_year(2025)),
    )
    previous_loss = calculate_pat_growth(
        growth_item("fin.pat", "20", fiscal_year(2026)),
        growth_item("fin.pat", "-10", fiscal_year(2025)),
    )
    zero_previous = calculate_pat_growth(
        growth_item("fin.pat", "20", fiscal_year(2026)),
        growth_item("fin.pat", "0", fiscal_year(2025)),
    )

    assert current_loss.status == CalculationStatus.COMPUTED
    assert current_loss.value == Decimal("-150.00")
    assert previous_loss.status == CalculationStatus.BLOCKED
    assert BlockingReason.NEGATIVE_DENOMINATOR in previous_loss.blocking_reasons
    assert zero_previous.status == CalculationStatus.BLOCKED
    assert BlockingReason.ZERO_DENOMINATOR in zero_previous.blocking_reasons


def test_negative_revenue_is_non_blocking_warning() -> None:
    result = calculate_revenue_growth(
        growth_item("fin.revenue_from_operations", "-10", fiscal_year(2026)),
        growth_item("fin.revenue_from_operations", "20", fiscal_year(2025)),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("-150.00")
    assert result.warnings == (CalculationWarning.NEGATIVE_REVENUE,)
    assert not result.blocking_reasons


@pytest.mark.parametrize("missing", ["current", "previous"])
def test_growth_missing_inputs_are_blocked(missing: str) -> None:
    current = (
        None
        if missing == "current"
        else growth_item("fin.revenue_from_operations", "100", fiscal_year(2026))
    )
    previous = (
        None
        if missing == "previous"
        else growth_item("fin.revenue_from_operations", "50", fiscal_year(2025))
    )

    result = calculate_revenue_growth(current, previous)

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.MISSING_INPUT in result.blocking_reasons


def test_growth_lineage_retains_periods_and_evidence() -> None:
    current = growth_item("fin.pat", "20", fiscal_year(2026), evidence="current-evidence")
    previous = growth_item("fin.pat", "10", fiscal_year(2025), evidence="previous-evidence")
    result = calculate_pat_growth(current, previous)

    by_period = {source.period.label: source for source in result.inputs if source.period}
    assert by_period["FY2026"].evidence_id == "current-evidence"
    assert by_period["FY2025"].evidence_id == "previous-evidence"
    assert by_period["FY2026"].field_key == by_period["FY2025"].field_key == "fin.pat"


@pytest.mark.parametrize(
    ("unit", "current", "previous"),
    [
        (Unit.INR, "20000000", "10000000"),
        (Unit.INR_THOUSAND, "20000", "10000"),
        (Unit.INR_LAKH, "200", "100"),
        (Unit.INR_MILLION, "20", "10"),
        (Unit.INR_CRORE, "2", "1"),
        (Unit.INR_BILLION, "0.02", "0.01"),
    ],
)
def test_growth_normalizes_every_supported_money_unit(
    unit: Unit, current: str, previous: str
) -> None:
    result = calculate_revenue_growth(
        growth_item("fin.revenue_from_operations", current, fiscal_year(2026), unit=unit),
        growth_item("fin.revenue_from_operations", previous, fiscal_year(2025), unit=unit),
    )

    assert result.value == Decimal("100.00")
    assert all(source.unit == Unit.INR_CRORE for source in result.inputs)
    assert {source.original_value for source in result.inputs} == {
        Decimal(previous),
        Decimal(current),
    }
    assert all(source.original_unit == unit.value for source in result.inputs)


def test_growth_rejects_unsupported_unit_and_preserves_evidence() -> None:
    result = calculate_pat_growth(
        growth_item("fin.pat", "20", fiscal_year(2026), unit=Unit.PERCENT),
        growth_item("fin.pat", "10", fiscal_year(2025), evidence="previous-evidence"),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.UNIT_INCOMPATIBLE in result.blocking_reasons
    assert {source.evidence_id for source in result.inputs} == {"ev_growth", "previous-evidence"}


@pytest.mark.parametrize(
    "current_period,previous_period",
    [
        (stub_period(date(2026, 6, 30)), stub_period(date(2025, 6, 30))),
        (fiscal_year(2026), fiscal_year(2024)),
    ],
)
def test_growth_accepts_same_duration_and_non_adjacent_periods(
    current_period, previous_period
) -> None:
    result = calculate_pat_growth(
        growth_item("fin.pat", "20", current_period),
        growth_item("fin.pat", "10", previous_period),
    )

    assert result.status == CalculationStatus.COMPUTED


@pytest.mark.parametrize(
    "current_period,previous_period",
    [
        (stub_period(date(2026, 6, 30)), fiscal_year(2025)),
        (stub_period(date(2026, 6, 30)), stub_period(date(2025, 9, 30))),
        (fiscal_year(2025), fiscal_year(2025)),
        (fiscal_year(2025), fiscal_year(2026)),
        (as_at(date(2026, 3, 31)), as_at(date(2025, 3, 31))),
        (None, fiscal_year(2025)),
    ],
)
def test_growth_rejects_non_comparable_periods(current_period, previous_period) -> None:
    result = calculate_pat_growth(
        growth_item("fin.pat", "20", current_period),
        growth_item("fin.pat", "10", previous_period),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.PERIOD_INCOMPATIBLE in result.blocking_reasons


def test_growth_rejects_invalid_period_metadata_and_basis_or_entity_mismatch() -> None:
    invalid_period = calculate_pat_growth(
        growth_item(
            "fin.pat",
            "20",
            None,
            period_label="quarterly",
            period_valid=False,
        ),
        growth_item("fin.pat", "10", fiscal_year(2025)),
    )
    basis = calculate_revenue_growth(
        growth_item("fin.revenue_from_operations", "20", fiscal_year(2026), basis="standalone"),
        growth_item("fin.revenue_from_operations", "10", fiscal_year(2025), basis="consolidated"),
    )
    entity = calculate_revenue_growth(
        growth_item("fin.revenue_from_operations", "20", fiscal_year(2026), entity="A"),
        growth_item("fin.revenue_from_operations", "10", fiscal_year(2025), entity="B"),
    )

    assert BlockingReason.PERIOD_INCOMPATIBLE in invalid_period.blocking_reasons
    assert BlockingReason.ACCOUNTING_BASIS_MISMATCH in basis.blocking_reasons
    assert BlockingReason.ENTITY_MISMATCH in entity.blocking_reasons


@pytest.mark.parametrize("value", ["NaN", "sNaN", "Infinity", "-Infinity"])
def test_calculation_result_rejects_non_finite_values(value: str) -> None:
    with pytest.raises(ValueError, match="finite"):
        CalculationResult(
            metric_key="financial.test",
            value=Decimal(value),
            unit=Unit.PERCENT,
            formula_id="financial.test.v1",
            formula_version="1",
            engine_version="test",
            status=CalculationStatus.COMPUTED,
            inputs=(),
        )


def test_growth_missing_both_inputs_has_two_contextual_issues() -> None:
    result = calculate_revenue_growth(None, None)

    missing = [
        issue for issue in result.validation_issues if issue.reason == BlockingReason.MISSING_INPUT
    ]
    assert len(missing) == 2
    assert {issue.field_key for issue in missing} == {"fin.revenue_from_operations"}
    assert {issue.expected_value for issue in missing} == {
        "current-period value",
        "previous-period value",
    }
    assert all(issue.detail for issue in missing)


def test_growth_missing_one_input_has_one_contextual_issue() -> None:
    result = calculate_pat_growth(
        None,
        item(key="fin.pat", value="10", period=fiscal_year(2025)),
    )

    missing = [
        issue for issue in result.validation_issues if issue.reason == BlockingReason.MISSING_INPUT
    ]
    assert len(missing) == 1
    assert missing[0].field_key == "fin.pat"
    assert missing[0].expected_value == "current-period value"
    assert "current-period" in (missing[0].detail or "")


def test_growth_period_issue_contains_current_and_previous_metadata() -> None:
    result = calculate_pat_growth(
        item(key="fin.pat", value="20", period=fiscal_year(2025)),
        item(key="fin.pat", value="10", period=fiscal_year(2026)),
    )

    issues = [
        issue
        for issue in result.validation_issues
        if issue.reason == BlockingReason.PERIOD_INCOMPATIBLE
    ]
    assert len(issues) == 1
    assert issues[0].field_key == "fin.pat"
    assert issues[0].actual_period == fiscal_year(2025)
    assert issues[0].expected_period == fiscal_year(2026)
    assert "current" in (issues[0].detail or "")


@pytest.mark.parametrize(
    ("calculator", "numerator_key", "denominator_key", "formula_id"),
    [
        (
            calculate_ebitda_margin,
            "kpi.ebitda",
            "fin.revenue_from_operations",
            "financial.ebitda_margin.v1",
        ),
        (
            calculate_pat_margin,
            "fin.pat",
            "fin.total_income",
            "financial.pat_margin_total_income.v1",
        ),
    ],
)
def test_margin_formulas_units_ids_and_lineage(
    calculator, numerator_key: str, denominator_key: str, formula_id: str
) -> None:
    numerator = item(
        key=numerator_key,
        value="25",
        period=fiscal_year(2026),
        evidence="numerator-evidence",
        original_value=Decimal("25"),
        original_unit=Unit.INR_MILLION.value,
        entity="Issuer A",
    )
    denominator = item(
        key=denominator_key,
        value="100",
        period=fiscal_year(2026),
        evidence="denominator-evidence",
        entity="Issuer A",
    )

    result = calculator(numerator, denominator)

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("25.00")
    assert result.unit == Unit.PERCENT
    assert result.formula_id == formula_id
    assert result.metric_key.startswith("financial.")
    assert {source.field_key for source in result.inputs} == {numerator_key, denominator_key}
    assert {source.evidence_id for source in result.inputs} == {
        "numerator-evidence",
        "denominator-evidence",
    }
    source = next(source for source in result.inputs if source.field_key == numerator_key)
    assert source.original_value == Decimal("25")
    assert source.original_unit == Unit.INR_MILLION.value


@pytest.mark.parametrize(
    ("calculator", "numerator_key", "denominator_key"),
    [
        (calculate_ebitda_margin, "kpi.ebitda", "fin.revenue_from_operations"),
        (calculate_pat_margin, "fin.pat", "fin.total_income"),
    ],
)
def test_margins_support_negative_numerators_and_decimal_rounding(
    calculator, numerator_key: str, denominator_key: str
) -> None:
    negative = calculator(
        item(key=numerator_key, value="-1.005", period=fiscal_year(2026)),
        item(key=denominator_key, value="2", period=fiscal_year(2026)),
    )
    fractional = calculator(
        item(key=numerator_key, value="1", period=fiscal_year(2026)),
        item(key=denominator_key, value="3", period=fiscal_year(2026)),
    )

    assert negative.status == CalculationStatus.COMPUTED
    assert negative.value == Decimal("-50.25")
    assert fractional.value == Decimal("33.33")


def test_ebitda_margin_negative_revenue_warns_and_zero_revenue_blocks() -> None:
    negative = calculate_ebitda_margin(
        item(key="kpi.ebitda", value="10", period=fiscal_year(2026)),
        item(key="fin.revenue_from_operations", value="-20", period=fiscal_year(2026)),
    )
    zero = calculate_ebitda_margin(
        item(key="kpi.ebitda", value="10", period=fiscal_year(2026)),
        item(key="fin.revenue_from_operations", value="0", period=fiscal_year(2026)),
    )

    assert negative.status == CalculationStatus.COMPUTED
    assert negative.value == Decimal("-50.00")
    assert negative.warnings == (CalculationWarning.NEGATIVE_REVENUE,)
    assert zero.status == CalculationStatus.BLOCKED
    assert BlockingReason.ZERO_DENOMINATOR in zero.blocking_reasons


def test_pat_margin_negative_total_income_has_distinct_warning_and_zero_blocks() -> None:
    negative = calculate_pat_margin(
        item(key="fin.pat", value="10", period=fiscal_year(2026)),
        item(key="fin.total_income", value="-20", period=fiscal_year(2026)),
    )
    zero = calculate_pat_margin(
        item(key="fin.pat", value="10", period=fiscal_year(2026)),
        item(key="fin.total_income", value="0", period=fiscal_year(2026)),
    )

    assert negative.status == CalculationStatus.COMPUTED
    assert negative.value == Decimal("-50.00")
    assert negative.warnings == (CalculationWarning.NEGATIVE_TOTAL_INCOME,)
    assert CalculationWarning.NEGATIVE_REVENUE not in negative.warnings
    assert zero.status == CalculationStatus.BLOCKED
    assert BlockingReason.ZERO_DENOMINATOR in zero.blocking_reasons


@pytest.mark.parametrize(
    ("calculator", "numerator_key", "denominator_key"),
    [
        (calculate_ebitda_margin, "kpi.ebitda", "fin.revenue_from_operations"),
        (calculate_pat_margin, "fin.pat", "fin.total_income"),
    ],
)
def test_margins_require_both_inputs_without_duplicate_missing_issues(
    calculator, numerator_key: str, denominator_key: str
) -> None:
    result = calculator(None, None)

    missing = [
        issue for issue in result.validation_issues if issue.reason == BlockingReason.MISSING_INPUT
    ]
    assert len(missing) == 2
    assert {issue.field_key for issue in missing} == {numerator_key, denominator_key}
    assert len(result.validation_issues) == len(set(result.validation_issues))


@pytest.mark.parametrize(
    ("calculator", "numerator_key", "denominator_key"),
    [
        (calculate_ebitda_margin, "kpi.ebitda", "fin.revenue_from_operations"),
        (calculate_pat_margin, "fin.pat", "fin.total_income"),
    ],
)
def test_margins_block_invalid_status_evidence_and_unit(
    calculator, numerator_key: str, denominator_key: str
) -> None:
    invalid_status = calculator(
        item(
            key=numerator_key,
            value="10",
            period=fiscal_year(2026),
            status=ValidationStatus.NEEDS_REVIEW,
        ),
        item(key=denominator_key, value="20", period=fiscal_year(2026)),
    )
    missing_evidence = calculator(
        item(key=numerator_key, value="10", period=fiscal_year(2026)),
        item(key=denominator_key, value="20", period=fiscal_year(2026), evidence=None),
    )
    unsupported_unit = calculator(
        item(key=numerator_key, value="10", period=fiscal_year(2026), unit=Unit.PERCENT),
        item(key=denominator_key, value="20", period=fiscal_year(2026)),
    )

    assert invalid_status.status == CalculationStatus.BLOCKED
    assert BlockingReason.INVALID_FACT in invalid_status.blocking_reasons
    assert missing_evidence.status == CalculationStatus.BLOCKED
    assert BlockingReason.MISSING_EVIDENCE in missing_evidence.blocking_reasons
    assert unsupported_unit.status == CalculationStatus.BLOCKED
    assert BlockingReason.UNIT_INCOMPATIBLE in unsupported_unit.blocking_reasons


@pytest.mark.parametrize(
    ("calculator", "numerator_key", "denominator_key"),
    [
        (calculate_ebitda_margin, "kpi.ebitda", "fin.revenue_from_operations"),
        (calculate_pat_margin, "fin.pat", "fin.total_income"),
    ],
)
def test_margins_require_matching_basis_and_entity(
    calculator, numerator_key: str, denominator_key: str
) -> None:
    basis = calculator(
        item(key=numerator_key, value="10", period=fiscal_year(2026), basis="standalone"),
        item(key=denominator_key, value="20", period=fiscal_year(2026), basis="consolidated"),
    )
    entity = calculator(
        item(key=numerator_key, value="10", period=fiscal_year(2026), entity="Issuer A"),
        item(key=denominator_key, value="20", period=fiscal_year(2026), entity="Issuer B"),
    )
    same = calculator(
        item(
            key=numerator_key,
            value="10",
            period=fiscal_year(2026),
            basis="standalone",
            entity="Issuer A",
        ),
        item(
            key=denominator_key,
            value="20",
            period=fiscal_year(2026),
            basis="standalone",
            entity="Issuer A",
        ),
    )

    assert basis.status == CalculationStatus.BLOCKED
    assert BlockingReason.ACCOUNTING_BASIS_MISMATCH in basis.blocking_reasons
    assert entity.status == CalculationStatus.BLOCKED
    assert BlockingReason.ENTITY_MISMATCH in entity.blocking_reasons
    assert same.status == CalculationStatus.COMPUTED


@pytest.mark.parametrize(
    "periods",
    [
        (fiscal_year(2026), fiscal_year(2026)),
        (stub_period(date(2026, 6, 30)), stub_period(date(2026, 6, 30))),
    ],
)
def test_margins_accept_matching_periods(periods) -> None:
    result = calculate_pat_margin(
        item(key="fin.pat", value="10", period=periods[0]),
        item(key="fin.total_income", value="20", period=periods[1]),
    )

    assert result.status == CalculationStatus.COMPUTED


def test_ebitda_margin_blocks_different_explicit_period_starts() -> None:
    numerator_period = stub_period(date(2025, 12, 31), date(2025, 1, 1))
    denominator_period = stub_period(date(2025, 12, 31), date(2025, 1, 2))

    result = calculate_ebitda_margin(
        item(key="kpi.ebitda", value="10", period=numerator_period),
        item(key="fin.revenue_from_operations", value="20", period=denominator_period),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert result.value is None
    issues = [
        issue
        for issue in result.validation_issues
        if issue.reason == BlockingReason.PERIOD_INCOMPATIBLE
    ]
    assert len(issues) == 1
    assert issues[0].field_key == "fin.revenue_from_operations"
    assert issues[0].expected_period == numerator_period
    assert issues[0].actual_period == denominator_period


def test_pat_margin_blocks_different_explicit_period_starts() -> None:
    numerator_period = stub_period(date(2026, 6, 30), start=date(2026, 4, 1))
    denominator_period = stub_period(date(2026, 6, 30), start=date(2026, 4, 2))

    result = calculate_pat_margin(
        item(key="fin.pat", value="10", period=numerator_period),
        item(key="fin.total_income", value="20", period=denominator_period),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert result.value is None
    issues = [
        issue
        for issue in result.validation_issues
        if issue.reason == BlockingReason.PERIOD_INCOMPATIBLE
    ]
    assert len(issues) == 1
    assert issues[0].field_key == "fin.total_income"
    assert issues[0].expected_period == numerator_period
    assert issues[0].actual_period == denominator_period


@pytest.mark.parametrize(
    "calculator,numerator_key,denominator_key",
    [
        (calculate_ebitda_margin, "kpi.ebitda", "fin.revenue_from_operations"),
        (calculate_pat_margin, "fin.pat", "fin.total_income"),
    ],
)
def test_margins_accept_matching_explicit_period_starts(
    calculator, numerator_key: str, denominator_key: str
) -> None:
    period = Period("FY", date(2026, 3, 31), 12, date(2025, 4, 1))

    result = calculator(
        item(key=numerator_key, value="10", period=period),
        item(key=denominator_key, value="20", period=period),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.validation_issues == ()


@pytest.mark.parametrize(
    "numerator_start,denominator_start",
    [(None, None), (date(2025, 4, 1), None)],
)
def test_margins_retain_compatibility_when_period_start_is_unavailable(
    numerator_start: date | None, denominator_start: date | None
) -> None:
    end = date(2026, 3, 31)
    numerator_period = Period("FY", end, 12, numerator_start)
    denominator_period = Period("FY", end, 12, denominator_start)

    result = calculate_pat_margin(
        item(key="fin.pat", value="10", period=numerator_period),
        item(key="fin.total_income", value="20", period=denominator_period),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.validation_issues == ()


@pytest.mark.parametrize(
    "numerator_period,denominator_period",
    [
        (fiscal_year(2026), fiscal_year(2025)),
        (fiscal_year(2026), stub_period(date(2026, 6, 30))),
        (stub_period(date(2026, 6, 30)), stub_period(date(2026, 9, 30))),
        (stub_period(date(2026, 6, 30)), None),
    ],
)
def test_margins_block_non_matching_or_invalid_periods(
    numerator_period, denominator_period
) -> None:
    result = calculate_ebitda_margin(
        item(key="kpi.ebitda", value="10", period=numerator_period),
        item(key="fin.revenue_from_operations", value="20", period=denominator_period),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.PERIOD_INCOMPATIBLE in result.blocking_reasons
    assert len(result.validation_issues) == len(set(result.validation_issues))


def test_margins_normalize_different_supported_units_without_intermediate_rounding() -> None:
    result = calculate_ebitda_margin(
        item(
            key="kpi.ebitda",
            value="20",
            unit=Unit.INR_MILLION,
            period=fiscal_year(2026),
        ),
        item(
            key="fin.revenue_from_operations",
            value="2",
            unit=Unit.INR_CRORE,
            period=fiscal_year(2026),
        ),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("100.00")
    assert all(source.unit == Unit.INR_CRORE for source in result.inputs)
    assert (
        next(source for source in result.inputs if source.field_key == "kpi.ebitda").original_unit
        == Unit.INR_MILLION.value
    )


def _unsafe_margin_item(key: str, value: str, period) -> CalculationInput:
    source = item(key=key, value="10", period=period)
    object.__setattr__(source, "value", Decimal(value))
    return source


@pytest.mark.parametrize("value", ["NaN", "sNaN", "Infinity", "-Infinity"])
def test_margins_block_non_finite_numerator_and_denominator(value: str) -> None:
    numerator = calculate_ebitda_margin(
        _unsafe_margin_item("kpi.ebitda", value, fiscal_year(2026)),
        item(key="fin.revenue_from_operations", value="20", period=fiscal_year(2026)),
    )
    denominator = calculate_pat_margin(
        item(key="fin.pat", value="10", period=fiscal_year(2026)),
        _unsafe_margin_item("fin.total_income", value, fiscal_year(2026)),
    )

    assert numerator.status == CalculationStatus.BLOCKED
    assert denominator.status == CalculationStatus.BLOCKED
    assert BlockingReason.INVALID_FACT in numerator.blocking_reasons
    assert BlockingReason.INVALID_FACT in denominator.blocking_reasons


# ROE requires the reporting period to carry an explicit opening date.
_ROE_FY26 = Period("FY", date(2026, 3, 31), 12, date(2025, 4, 1))


def roe_item(key: str, value: str, period, **kwargs) -> CalculationInput:
    return item(key=key, value=value, period=period, **kwargs)


def debt_item(key: str, value: str, period, **kwargs) -> CalculationInput:
    return item(key=key, value=value, period=period, **kwargs)


def test_roe_computes_average_equity_with_formula_metadata_and_lineage() -> None:
    result = calculate_roe(
        roe_item("fin.pat", "10", _ROE_FY26, evidence="pat-evidence"),
        roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1)), evidence="opening-evidence"),
        roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31)), evidence="closing-evidence"),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("20.00")
    assert result.unit == Unit.PERCENT
    assert result.formula_id == "financial.roe_average_equity.v1"
    assert {source.evidence_id for source in result.inputs} == {
        "pat-evidence",
        "opening-evidence",
        "closing-evidence",
    }
    assert len(result.inputs) == 3


@pytest.mark.parametrize(
    "missing_args",
    [
        (
            None,
            roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
            roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31))),
        ),
        (
            roe_item("fin.pat", "10", _ROE_FY26),
            None,
            roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31))),
        ),
        (
            roe_item("fin.pat", "10", _ROE_FY26),
            roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
            None,
        ),
    ],
)
def test_roe_blocks_missing_required_inputs(missing_args) -> None:
    result = calculate_roe(*missing_args)

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.MISSING_INPUT in result.blocking_reasons
    assert len(result.validation_issues) == len(set(result.validation_issues))


@pytest.mark.parametrize(
    ("opening", "closing", "reason"),
    [
        ("10", "-10", BlockingReason.ZERO_DENOMINATOR),
        ("-20", "-30", BlockingReason.NEGATIVE_DENOMINATOR),
    ],
)
def test_roe_blocks_non_positive_average_equity(opening: str, closing: str, reason) -> None:
    result = calculate_roe(
        roe_item("fin.pat", "10", _ROE_FY26),
        roe_item("fin.total_equity", opening, as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", closing, as_at(date(2026, 3, 31))),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert reason in result.blocking_reasons


def test_roe_allows_negative_pat_and_rounds_final_result() -> None:
    result = calculate_roe(
        roe_item("fin.pat", "-1.005", _ROE_FY26),
        roe_item("fin.total_equity", "2", as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", "2", as_at(date(2026, 3, 31))),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("-50.25")


def test_roe_accepts_exact_stub_start_and_end_boundaries() -> None:
    pat_period = stub_period(date(2025, 6, 30), start=date(2025, 4, 1))
    result = calculate_roe(
        roe_item("fin.pat", "10", pat_period),
        roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", "60", as_at(date(2025, 6, 30))),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("20.00")


_FY26_NO_START = Period("FY", date(2026, 3, 31), 12)  # a year whose start was not recorded


def test_roe_without_a_recorded_start_opens_on_the_previous_year_end() -> None:
    # (17.2 + 19.7) / 2 = 18.45 ; 2.5 / 18.45 * 100 = 13.55
    result = calculate_roe(
        roe_item("fin.pat", "2.5", _FY26_NO_START),
        roe_item("fin.total_equity", "17.2", as_at(date(2025, 3, 31))),
        roe_item("fin.total_equity", "19.7", as_at(date(2026, 3, 31))),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("13.55")


@pytest.mark.parametrize(
    "opening_date",
    [date(2024, 3, 31), date(2025, 4, 1), date(2025, 6, 30), date(2026, 3, 31)],
)
def test_roe_without_a_recorded_start_rejects_any_other_opening_date(opening_date: date) -> None:
    result = calculate_roe(
        roe_item("fin.pat", "2.5", _FY26_NO_START),
        roe_item("fin.total_equity", "17.2", as_at(opening_date)),
        roe_item("fin.total_equity", "19.7", as_at(date(2026, 3, 31))),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.PERIOD_INCOMPATIBLE in result.blocking_reasons


def test_roe_without_a_recorded_start_never_guesses_for_a_stub() -> None:
    stub_without_start = Period("STUB", date(2025, 6, 30), 3)
    result = calculate_roe(
        roe_item("fin.pat", "1", stub_without_start),
        roe_item("fin.total_equity", "17.2", as_at(date(2025, 3, 31))),
        roe_item("fin.total_equity", "19.7", as_at(date(2025, 6, 30))),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.PERIOD_INCOMPATIBLE in result.blocking_reasons


def test_roe_without_a_recorded_start_blocks_when_closing_equity_is_not_the_year_end() -> None:
    result = calculate_roe(
        roe_item("fin.pat", "2.5", _FY26_NO_START),
        roe_item("fin.total_equity", "17.2", as_at(date(2025, 3, 31))),
        roe_item("fin.total_equity", "20.0", as_at(date(2026, 6, 30))),
    )

    assert result.status == CalculationStatus.BLOCKED


@pytest.mark.parametrize(
    "opening_date",
    [date(2024, 3, 31), date(2025, 3, 31), date(2025, 4, 2)],
)
def test_roe_rejects_opening_equity_not_at_exact_fy_start(opening_date: date) -> None:
    result = calculate_roe(
        roe_item("fin.pat", "10", _ROE_FY26),
        roe_item("fin.total_equity", "40", as_at(opening_date)),
        roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31))),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert result.value is None
    assert BlockingReason.PERIOD_INCOMPATIBLE in result.blocking_reasons


@pytest.mark.parametrize(
    ("opening_period", "closing_period"),
    [
        (as_at(date(2025, 4, 1)), as_at(date(2026, 4, 1))),
        (fiscal_year(2025), as_at(date(2026, 3, 31))),
        (as_at(date(2025, 4, 1)), fiscal_year(2026)),
    ],
)
def test_roe_rejects_mismatched_or_non_as_at_equity_boundaries(
    opening_period, closing_period
) -> None:
    result = calculate_roe(
        roe_item("fin.pat", "10", _ROE_FY26),
        roe_item("fin.total_equity", "40", opening_period),
        roe_item("fin.total_equity", "60", closing_period),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert result.value is None
    assert BlockingReason.PERIOD_INCOMPATIBLE in result.blocking_reasons


def test_roe_blocks_missing_or_invalid_pat_boundaries() -> None:
    missing_start = calculate_roe(
        roe_item("fin.pat", "10", Period("FY", date(2026, 3, 31), 12)),
        roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31))),
    )
    invalid_period = calculate_roe(
        roe_item(
            "fin.pat",
            "10",
            Period("FY", date(2026, 3, 31), 12),
            period_valid=False,
            period_label="FY2026-invalid",
        ),
        roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31))),
    )

    for result in (missing_start, invalid_period):
        assert result.status == CalculationStatus.BLOCKED
        assert result.value is None
        assert BlockingReason.PERIOD_INCOMPATIBLE in result.blocking_reasons


@pytest.mark.parametrize(
    "mutator",
    [
        lambda: ("entity", "Other Issuer"),
        lambda: ("basis", "standalone"),
    ],
)
def test_roe_blocks_entity_and_accounting_basis_mismatch(mutator) -> None:
    key, value = mutator()
    base = {key: value}
    result = calculate_roe(
        roe_item("fin.pat", "10", _ROE_FY26, entity="Issuer A", basis="consolidated"),
        roe_item(
            "fin.total_equity",
            "40",
            as_at(date(2025, 4, 1)),
            entity="Issuer A",
            basis="consolidated",
        ),
        roe_item(
            "fin.total_equity",
            "60",
            as_at(date(2026, 3, 31)),
            entity=base.get("entity", "Issuer A"),
            basis=base.get("basis", "consolidated"),
        ),
    )

    expected = (
        BlockingReason.ENTITY_MISMATCH
        if key == "entity"
        else BlockingReason.ACCOUNTING_BASIS_MISMATCH
    )
    assert result.status == CalculationStatus.BLOCKED
    assert expected in result.blocking_reasons


def test_roe_blocks_missing_basis_evidence_invalid_status_units_periods_and_non_finite() -> None:
    missing_basis = calculate_roe(
        roe_item("fin.pat", "10", _ROE_FY26, basis=None),
        roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31))),
    )
    missing_evidence = calculate_roe(
        roe_item("fin.pat", "10", _ROE_FY26, evidence=None),
        roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31))),
    )
    invalid_status = calculate_roe(
        roe_item("fin.pat", "10", _ROE_FY26, status=ValidationStatus.NEEDS_REVIEW),
        roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31))),
    )
    unsupported_unit = calculate_roe(
        roe_item("fin.pat", "10", _ROE_FY26, unit=Unit.PERCENT),
        roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31))),
    )
    incompatible_period = calculate_roe(
        roe_item("fin.pat", "10", _ROE_FY26),
        roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", "60", as_at(date(2025, 4, 30))),
    )
    non_finite = _unsafe_margin_item("fin.pat", "NaN", fiscal_year(2026))
    non_finite_result = calculate_roe(
        non_finite,
        roe_item("fin.total_equity", "40", as_at(date(2025, 4, 1))),
        roe_item("fin.total_equity", "60", as_at(date(2026, 3, 31))),
    )

    assert BlockingReason.ACCOUNTING_BASIS_MISMATCH in missing_basis.blocking_reasons
    assert BlockingReason.MISSING_EVIDENCE in missing_evidence.blocking_reasons
    assert BlockingReason.INVALID_FACT in invalid_status.blocking_reasons
    assert BlockingReason.UNIT_INCOMPATIBLE in unsupported_unit.blocking_reasons
    assert BlockingReason.PERIOD_INCOMPATIBLE in incompatible_period.blocking_reasons
    assert BlockingReason.INVALID_FACT in non_finite_result.blocking_reasons


def test_debt_to_equity_computes_combined_borrowings_and_excludes_leases() -> None:
    result = calculate_debt_to_equity(
        debt_item("fin.borrowings_long_term", "20", as_at(date(2026, 3, 31)), evidence="long"),
        debt_item("fin.borrowings_short_term", "10", as_at(date(2026, 3, 31)), evidence="short"),
        debt_item("fin.total_equity", "100", as_at(date(2026, 3, 31)), evidence="equity"),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("0.30")
    assert result.unit == Unit.TIMES
    assert result.formula_id == "financial.debt_to_equity.v1"
    assert {source.field_key for source in result.inputs} == {
        "fin.borrowings_long_term",
        "fin.borrowings_short_term",
        "fin.total_equity",
    }
    assert "fin.lease_liabilities_long_term" not in {source.field_key for source in result.inputs}


@pytest.mark.parametrize(
    "missing_args",
    [
        (
            None,
            debt_item("fin.borrowings_short_term", "10", as_at(date(2026, 3, 31))),
            debt_item("fin.total_equity", "100", as_at(date(2026, 3, 31))),
        ),
        (
            debt_item("fin.borrowings_long_term", "20", as_at(date(2026, 3, 31))),
            None,
            debt_item("fin.total_equity", "100", as_at(date(2026, 3, 31))),
        ),
        (
            debt_item("fin.borrowings_long_term", "20", as_at(date(2026, 3, 31))),
            debt_item("fin.borrowings_short_term", "10", as_at(date(2026, 3, 31))),
            None,
        ),
    ],
)
def test_debt_to_equity_blocks_missing_components(missing_args) -> None:
    result = calculate_debt_to_equity(*missing_args)

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.MISSING_INPUT in result.blocking_reasons
    assert len(result.validation_issues) == len(set(result.validation_issues))


@pytest.mark.parametrize("equity", ["0", "-1"])
def test_debt_to_equity_blocks_non_positive_equity(equity: str) -> None:
    result = calculate_debt_to_equity(
        debt_item("fin.borrowings_long_term", "20", as_at(date(2026, 3, 31))),
        debt_item("fin.borrowings_short_term", "10", as_at(date(2026, 3, 31))),
        debt_item("fin.total_equity", equity, as_at(date(2026, 3, 31))),
    )

    assert result.status == CalculationStatus.BLOCKED
    expected = (
        BlockingReason.ZERO_DENOMINATOR if equity == "0" else BlockingReason.NEGATIVE_DENOMINATOR
    )
    assert expected in result.blocking_reasons


@pytest.mark.parametrize("negative_key", ["fin.borrowings_long_term", "fin.borrowings_short_term"])
def test_debt_to_equity_blocks_negative_borrowings(negative_key: str) -> None:
    long_value = "-20" if negative_key == "fin.borrowings_long_term" else "20"
    short_value = "-10" if negative_key == "fin.borrowings_short_term" else "10"
    result = calculate_debt_to_equity(
        debt_item("fin.borrowings_long_term", long_value, as_at(date(2026, 3, 31))),
        debt_item("fin.borrowings_short_term", short_value, as_at(date(2026, 3, 31))),
        debt_item("fin.total_equity", "100", as_at(date(2026, 3, 31))),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.INVALID_FACT in result.blocking_reasons


def test_debt_to_equity_validates_entity_basis_period_evidence_units_and_non_finite() -> None:
    entity = calculate_debt_to_equity(
        debt_item("fin.borrowings_long_term", "20", as_at(date(2026, 3, 31)), entity="A"),
        debt_item("fin.borrowings_short_term", "10", as_at(date(2026, 3, 31)), entity="A"),
        debt_item("fin.total_equity", "100", as_at(date(2026, 3, 31)), entity="B"),
    )
    basis = calculate_debt_to_equity(
        debt_item("fin.borrowings_long_term", "20", as_at(date(2026, 3, 31)), basis="standalone"),
        debt_item("fin.borrowings_short_term", "10", as_at(date(2026, 3, 31)), basis="standalone"),
        debt_item("fin.total_equity", "100", as_at(date(2026, 3, 31)), basis="consolidated"),
    )
    period = calculate_debt_to_equity(
        debt_item("fin.borrowings_long_term", "20", as_at(date(2026, 3, 31))),
        debt_item("fin.borrowings_short_term", "10", as_at(date(2026, 3, 31))),
        debt_item("fin.total_equity", "100", as_at(date(2025, 3, 31))),
    )
    evidence = calculate_debt_to_equity(
        debt_item("fin.borrowings_long_term", "20", as_at(date(2026, 3, 31)), evidence=None),
        debt_item("fin.borrowings_short_term", "10", as_at(date(2026, 3, 31))),
        debt_item("fin.total_equity", "100", as_at(date(2026, 3, 31))),
    )
    unsupported = calculate_debt_to_equity(
        debt_item("fin.borrowings_long_term", "20", as_at(date(2026, 3, 31)), unit=Unit.PERCENT),
        debt_item("fin.borrowings_short_term", "10", as_at(date(2026, 3, 31))),
        debt_item("fin.total_equity", "100", as_at(date(2026, 3, 31))),
    )
    non_finite = calculate_debt_to_equity(
        _unsafe_margin_item("fin.borrowings_long_term", "Infinity", as_at(date(2026, 3, 31))),
        debt_item("fin.borrowings_short_term", "10", as_at(date(2026, 3, 31))),
        debt_item("fin.total_equity", "100", as_at(date(2026, 3, 31))),
    )

    assert BlockingReason.ENTITY_MISMATCH in entity.blocking_reasons
    assert BlockingReason.ACCOUNTING_BASIS_MISMATCH in basis.blocking_reasons
    assert BlockingReason.PERIOD_INCOMPATIBLE in period.blocking_reasons
    assert BlockingReason.MISSING_EVIDENCE in evidence.blocking_reasons
    assert BlockingReason.UNIT_INCOMPATIBLE in unsupported.blocking_reasons
    assert BlockingReason.INVALID_FACT in non_finite.blocking_reasons


def test_debt_to_equity_normalizes_supported_units_and_rounds_final_result() -> None:
    result = calculate_debt_to_equity(
        debt_item(
            "fin.borrowings_long_term", "100", as_at(date(2026, 3, 31)), unit=Unit.INR_MILLION
        ),
        debt_item(
            "fin.borrowings_short_term", "500000000", as_at(date(2026, 3, 31)), unit=Unit.INR
        ),
        debt_item("fin.total_equity", "120", as_at(date(2026, 3, 31)), unit=Unit.INR_CRORE),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("0.50")
    assert all(source.original_unit is not None for source in result.inputs)


def test_post_issue_shares_calculate_without_adding_ofs_and_retain_lineage() -> None:
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", "1000000", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "250000", unit=Unit.SHARES),
        item("capital.post_offer_shares", "1250000", unit=Unit.SHARES),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("1250000")
    assert result.unit == Unit.SHARES
    assert result.formula_id == "capital.post_issue_shares.v1"
    assert {source.field_key for source in result.inputs} == {
        "capital.pre_offer_shares",
        "issue.fresh_issue_shares",
        "capital.post_offer_shares",
    }


def test_post_issue_shares_accept_explicit_zero_fresh_issue() -> None:
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", "5000000", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "0", unit=Unit.SHARES),
        item("capital.post_offer_shares", "5000000", unit=Unit.SHARES),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("5000000")


def test_post_issue_shares_add_large_count_without_rounding() -> None:
    pre = "9999999999999999999999999999999999999999"
    fresh = "1"
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", pre, unit=Unit.SHARES),
        item("issue.fresh_issue_shares", fresh, unit=Unit.SHARES),
        item("capital.post_offer_shares", "1" + "0" * 40, unit=Unit.SHARES),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("1" + "0" * 40)


def test_post_issue_shares_add_large_positive_exponent_exactly() -> None:
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", "1E+100000", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "1", unit=Unit.SHARES),
        item(
            "capital.post_offer_shares",
            "1" + "0" * 99999 + "1",
            unit=Unit.SHARES,
        ),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("1" + "0" * 99999 + "1")


def test_post_issue_shares_add_at_positive_exponent_boundary_exactly() -> None:
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", "1E+1000000", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "1E+1000000", unit=Unit.SHARES),
        item("capital.post_offer_shares", "2E+1000000", unit=Unit.SHARES),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("2E+1000000")
    assert result.value.adjusted() == 1_000_000


def test_post_issue_shares_add_large_negative_exponent_exactly() -> None:
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", "1E-100000", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "1E-100000", unit=Unit.SHARES),
        item("capital.post_offer_shares", "2E-100000", unit=Unit.SHARES),
    )

    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("2E-100000")


def test_post_issue_shares_block_when_exact_sum_exceeds_exponent_boundary() -> None:
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", "9E+1000000", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "9E+1000000", unit=Unit.SHARES),
        item("capital.post_offer_shares", "1.8E+1000001", unit=Unit.SHARES),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert result.value is None
    assert any(
        issue.detail and "share addition failed" in issue.detail
        for issue in result.validation_issues
    )


def test_post_issue_shares_block_beyond_arithmetic_exponent_boundary() -> None:
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", "1E+1000001", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "1", unit=Unit.SHARES),
        item("capital.post_offer_shares", "1E+1000001", unit=Unit.SHARES),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert result.value is None
    assert any(
        issue.detail and "share addition failed" in issue.detail
        for issue in result.validation_issues
    )


def test_post_issue_shares_require_extracted_post_offer_shares() -> None:
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", "100", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "10", unit=Unit.SHARES),
        None,
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.MISSING_INPUT in result.blocking_reasons
    assert result.value is None


@pytest.mark.parametrize(
    "pre, fresh, post, reason",
    [
        ("100", None, "100", BlockingReason.MISSING_INPUT),
        (None, "10", "110", BlockingReason.MISSING_INPUT),
        ("-1", "10", "9", BlockingReason.INVALID_FACT),
        ("100", "-1", "99", BlockingReason.INVALID_FACT),
        ("100", "10", "111", BlockingReason.INVALID_FACT),
    ],
)
def test_post_issue_shares_block_invalid_or_missing_inputs(pre, fresh, post, reason) -> None:
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", pre, unit=Unit.SHARES) if pre is not None else None,
        item("issue.fresh_issue_shares", fresh, unit=Unit.SHARES) if fresh is not None else None,
        item("capital.post_offer_shares", post, unit=Unit.SHARES) if post is not None else None,
    )

    assert result.status == CalculationStatus.BLOCKED
    assert reason in result.blocking_reasons
    assert result.value is None


def test_post_issue_shares_block_invalid_status_missing_evidence_and_unit() -> None:
    result = calculate_post_issue_shares(
        item("capital.pre_offer_shares", "100", unit=Unit.SHARES, evidence=None),
        item("issue.fresh_issue_shares", "10", unit=Unit.INR, status=ValidationStatus.INVALID),
        item("capital.post_offer_shares", "110", unit=Unit.SHARES),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.MISSING_EVIDENCE in result.blocking_reasons
    assert BlockingReason.INVALID_FACT in result.blocking_reasons
    assert BlockingReason.UNIT_INCOMPATIBLE in result.blocking_reasons


def test_post_issue_market_caps_use_reconciled_shares_and_round_half_up() -> None:
    inputs = (
        item("capital.pre_offer_shares", "1000000", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "0", unit=Unit.SHARES),
        item("capital.post_offer_shares", "1000000", unit=Unit.SHARES),
        item("issue.price_band_low", "10.05", unit=Unit.INR_PER_SHARE),
        item("issue.price_band_high", "11.00", unit=Unit.INR_PER_SHARE),
    )
    floor = calculate_post_issue_market_cap_floor(*inputs)
    cap = calculate_post_issue_market_cap_cap(*inputs)

    assert floor.status == CalculationStatus.COMPUTED
    assert floor.value == Decimal("1.01")
    assert floor.unit == Unit.INR_CRORE
    assert floor.formula_id == "valuation.post_issue_market_cap_floor.v1"
    assert cap.status == CalculationStatus.COMPUTED
    assert cap.value == Decimal("1.10")
    assert cap.formula_id == "valuation.post_issue_market_cap_cap.v1"
    assert {source.field_key for source in floor.inputs} == {
        "capital.pre_offer_shares",
        "issue.fresh_issue_shares",
        "capital.post_offer_shares",
        "issue.price_band_low",
        "issue.price_band_high",
    }


@pytest.mark.parametrize(
    "low, high",
    [("0", "10"), ("-1", "10"), ("10", "10"), ("11", "10")],
)
def test_post_issue_market_caps_block_invalid_price_bands(low: str, high: str) -> None:
    result = calculate_post_issue_market_cap_floor(
        item("capital.pre_offer_shares", "1000000", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "0", unit=Unit.SHARES),
        item("capital.post_offer_shares", "1000000", unit=Unit.SHARES),
        item("issue.price_band_low", low, unit=Unit.INR_PER_SHARE),
        item("issue.price_band_high", high, unit=Unit.INR_PER_SHARE),
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.INVALID_FACT in result.blocking_reasons
    assert result.value is None


def test_post_issue_market_caps_require_both_price_endpoints() -> None:
    result = calculate_post_issue_market_cap_floor(
        item("capital.pre_offer_shares", "1000000", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "0", unit=Unit.SHARES),
        item("capital.post_offer_shares", "1000000", unit=Unit.SHARES),
        item("issue.price_band_low", "100", unit=Unit.INR_PER_SHARE),
        None,
    )

    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.MISSING_INPUT in result.blocking_reasons
    assert result.value is None


def test_post_issue_market_caps_block_when_share_reconciliation_fails() -> None:
    args = (
        item("capital.pre_offer_shares", "1000000", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "250000", unit=Unit.SHARES),
        item("capital.post_offer_shares", "1250001", unit=Unit.SHARES),
        item("issue.price_band_low", "100", unit=Unit.INR_PER_SHARE),
        item("issue.price_band_high", "110", unit=Unit.INR_PER_SHARE),
    )

    floor = calculate_post_issue_market_cap_floor(*args)
    cap = calculate_post_issue_market_cap_cap(*args)

    assert floor.status == CalculationStatus.BLOCKED
    assert cap.status == CalculationStatus.BLOCKED
    assert BlockingReason.INVALID_FACT in floor.blocking_reasons
    assert BlockingReason.INVALID_FACT in cap.blocking_reasons
    assert floor.value is None and cap.value is None


def test_post_issue_market_caps_block_zero_or_negative_reconciled_shares() -> None:
    for post in ("0", "-1"):
        result = calculate_post_issue_market_cap_floor(
            item("capital.pre_offer_shares", post, unit=Unit.SHARES),
            item("issue.fresh_issue_shares", "0", unit=Unit.SHARES),
            item("capital.post_offer_shares", post, unit=Unit.SHARES),
            item("issue.price_band_low", "100", unit=Unit.INR_PER_SHARE),
            item("issue.price_band_high", "110", unit=Unit.INR_PER_SHARE),
        )

        assert result.status == CalculationStatus.BLOCKED
        assert result.value is None


@pytest.mark.parametrize(
    ("shares", "price", "cap", "blocked"),
    [("1E+100000", "1", "2", False), ("1", "1E+100000", "2E+100000", True)],
)
def test_post_issue_market_caps_handle_extreme_decimal_values(
    shares: str, price: str, cap: str, blocked: bool
) -> None:
    result = calculate_post_issue_market_cap_floor(
        item("capital.pre_offer_shares", shares, unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "0", unit=Unit.SHARES),
        item("capital.post_offer_shares", shares, unit=Unit.SHARES),
        item("issue.price_band_low", price, unit=Unit.INR_PER_SHARE),
        item("issue.price_band_high", cap, unit=Unit.INR_PER_SHARE),
    )

    if blocked:
        assert result.status == CalculationStatus.BLOCKED
        assert result.value is None
        assert any(
            issue.detail and "arithmetic failed" in issue.detail
            for issue in result.validation_issues
        )
    else:
        assert result.status == CalculationStatus.COMPUTED
        assert result.value is not None
