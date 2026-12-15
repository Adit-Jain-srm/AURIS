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
    InputRequirement,
    build_result,
    validate_inputs,
)
from app.extraction.periods import as_at, fiscal_year, stub_period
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
    "status", [CalculationStatus.BLOCKED, CalculationStatus.CONDITIONAL, CalculationStatus.MANUAL_REVIEW]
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
    assert adapted.period == fiscal_year(2026)
    assert adapted.accounting_basis == "consolidated_restated"
    assert adapted.entity == "Issuer A"
    assert adapted.evidence_id == "evidence-1"


@pytest.mark.parametrize(
    ("label", "period_end", "period_months", "expected"),
    [
        ("FY2026", date(2026, 3, 31), 12, fiscal_year(2026)),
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
