from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.calculations.contracts import (
    ENGINE_VERSION,
    BlockingReason,
    CalculationInput,
    CalculationLineage,
    CalculationResult,
    CalculationStatus,
    CalculationWarning,
)
from app.calculations.persistence import (
    input_snapshot_hash,
    numeric_compatibility_projection,
    persist_result,
)
from app.calculations.validation import ValidationIssue
from app.db import Base, make_engine
from app.extraction.periods import Period
from app.extraction.units import Unit
from app.models import FieldRole, Metric, MetricStatus, Run, RunStatus, ValidationStatus


@pytest.fixture
def session() -> Session:
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


def _result(status: CalculationStatus = CalculationStatus.COMPUTED) -> CalculationResult:
    item = CalculationInput(
        field_id=uuid.uuid4(),
        field_key="fin.pat",
        value=Decimal("12345678901234567890.123456789123"),
        unit=Unit.INR_CRORE,
        period=Period("FY", date(2026, 3, 31), 12, date(2025, 4, 1)),
        accounting_basis="standalone",
        entity="issuer",
        evidence_id="ev_source",
        role=FieldRole.CANONICAL,
        validation_status=ValidationStatus.VALID,
        document_id=uuid.uuid4(),
        original_value=Decimal("123456789012345678901.123456789123"),
        original_unit="INR_crore",
    )
    reasons = (BlockingReason.MISSING_INPUT,) if status == CalculationStatus.BLOCKED else ()
    issue = (
        (
            ValidationIssue(
                BlockingReason.MISSING_INPUT, field_key="fin.pat", detail="input unavailable"
            ),
        )
        if reasons
        else ()
    )
    value = (
        None
        if status in {CalculationStatus.BLOCKED, CalculationStatus.MANUAL_REVIEW}
        else Decimal("12345678901234567890123456789.123456789123")
    )
    return CalculationResult(
        metric_key="financial.pat_growth",
        value=value,
        unit=Unit.PERCENT,
        formula_id="financial.pat_growth.v1",
        formula_version="1",
        engine_version=ENGINE_VERSION,
        status=status,
        inputs=(CalculationLineage.from_input(item),),
        blocking_reasons=reasons,
        warnings=(CalculationWarning.NEGATIVE_REVENUE,),
        validation_issues=issue,
    )


def _run(session: Session) -> uuid.UUID:
    run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
    session.add(run)
    session.flush()
    return run.id


def test_exact_value_lineage_and_numeric_projection_are_lossless_or_null(session: Session) -> None:
    run_id = _run(session)
    result = _result()
    row = persist_result(session, run_id, result)
    session.flush()
    restored = session.get(Metric, row.id)
    assert restored is not None
    assert restored.exact_value == str(result.value)
    assert restored.value is None  # exceeds Numeric(38,10), so no rounded projection
    payload_input = restored.result_payload["inputs"][0]  # type: ignore[index]
    assert payload_input["normalized_value"] == str(result.inputs[0].value)
    assert payload_input["original_value"] == str(result.inputs[0].original_value)
    assert payload_input["evidence_id"] == "ev_source"
    assert payload_input["period"] == {
        "kind": "FY",
        "start": "2025-04-01",
        "end": "2026-03-31",
        "months": 12,
    }
    assert restored.result_payload["warnings"] == ["negative_revenue"]  # type: ignore[index]


def test_representable_legacy_numeric_column_is_populated_without_rounding(
    session: Session,
) -> None:
    run_id = _run(session)
    result = replace(_result(), value=Decimal("123.125"))
    row = persist_result(session, run_id, result)
    session.flush()
    assert row.value == Decimal("123.1250000000")
    assert row.exact_value == "123.125"


def test_numeric_projection_never_rounds_and_accepts_exact_values() -> None:
    assert numeric_compatibility_projection(Decimal("123.125")) == Decimal("123.1250000000")
    assert numeric_compatibility_projection(Decimal("1234567890123456789012345678")) == Decimal(
        "1234567890123456789012345678.0000000000"
    )
    assert numeric_compatibility_projection(Decimal("0.12345678901")) is None
    assert numeric_compatibility_projection(Decimal("1E+29")) is None


def test_snapshot_idempotency_revision_and_formula_engine_identity(session: Session) -> None:
    run_id = _run(session)
    first_result = _result()
    first = persist_result(session, run_id, first_result)
    same_source_new_row_id = replace(
        first_result,
        inputs=(replace(first_result.inputs[0], field_id=uuid.uuid4()),),
    )
    assert input_snapshot_hash(first_result) == input_snapshot_hash(same_source_new_row_id)
    assert persist_result(session, run_id, same_source_new_row_id).id == first.id
    changed = replace(first_result, inputs=(replace(first_result.inputs[0], value=Decimal("2")),))
    second = persist_result(session, run_id, changed)
    assert second.id != first.id and second.revision == 2
    assert first.freshness_status == "stale" and first.status == MetricStatus.STALE
    next_formula = replace(changed, formula_version="2")
    third = persist_result(session, run_id, next_formula)
    assert third.revision == 3
    next_engine = replace(next_formula, engine_version="calculation-engine-test")
    fourth = persist_result(session, run_id, next_engine)
    assert fourth.revision == 4


@pytest.mark.parametrize(
    "status",
    [CalculationStatus.BLOCKED, CalculationStatus.CONDITIONAL, CalculationStatus.MANUAL_REVIEW],
)
def test_noncomputed_status_and_validation_payload_are_preserved(
    session: Session, status: CalculationStatus
) -> None:
    run_id = _run(session)
    row = persist_result(session, run_id, _result(status))
    session.flush()
    assert row.calculation_status == status.value
    assert row.result_payload["calculation_status"] == status.value  # type: ignore[index]
    assert row.warnings == ["negative_revenue"]
    if status == CalculationStatus.BLOCKED:
        assert row.blocking_reasons == ["missing_input"]
        assert row.validation_issues[0]["detail"] == "input unavailable"
    else:
        assert row.status == MetricStatus.BLOCKED  # conservative legacy projection
