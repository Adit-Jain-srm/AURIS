"""Compare: two runs, or one run since it was first read. Synthetic values only."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.db import Base, make_engine
from app.models import (
    Confidentiality,
    Document,
    DocumentType,
    ExtractedField,
    ExtractionMethod,
    FieldRole,
    Metric,
    MetricStatus,
    Run,
    RunStatus,
    ValidationStatus,
)
from app.review.compare import compare_runs

DOC = uuid.uuid4()


def _session() -> Session:
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    session.add(
        Document(
            id=DOC,
            filename="synthetic-anchor.pdf",
            doc_type=DocumentType.RHP,
            classification_method="manual",
            content_type="application/pdf",
            size_bytes=1,
            sha256="c" * 64,
            confidentiality=Confidentiality.PUBLIC,
            is_synthetic=True,
            storage_key="synthetic/anchor.pdf",
        )
    )
    session.flush()
    return session


def _run(session: Session) -> uuid.UUID:
    run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
    session.add(run)
    session.flush()
    return run.id


def _fact(
    session: Session, run_id: uuid.UUID, key: str, value: str, *, page: int = 1,
    supersedes: uuid.UUID | None = None, text: bool = False,
) -> uuid.UUID:  # fmt: skip
    row = ExtractedField(
        run_id=run_id,
        document_id=DOC,
        field_key=key,
        role=FieldRole.CANONICAL,
        raw_value=value,
        value_text=value if text else None,
        value_decimal=None if text else Decimal(value),
        value_decimal_exact=None if text else value,
        normalized_unit=None if text else "INR_per_share",
        method=ExtractionMethod.NATIVE_TEXT,
        validation_status=ValidationStatus.VALID,
        page_number=page,
        supersedes_id=supersedes,
    )
    session.add(row)
    session.flush()
    return row.id


def _metric(session: Session, run_id: uuid.UUID, value: str, minutes: int) -> None:
    """A saved result `minutes` from now (negative: before the test's corrections)."""
    session.add(
        Metric(
            run_id=run_id,
            metric_key="valuation.pe_cap_diluted",
            value=Decimal(value),
            exact_value=value,
            unit="times",
            formula="price / eps",
            inputs=[],
            status=MetricStatus.COMPUTED,
            engine_version="test",
            freshness_status="fresh",
            computed_at=datetime.now(UTC) + timedelta(minutes=minutes),
            revision=minutes + 100,
        )
    )
    session.flush()


def test_since_first_read_shows_a_reviewer_correction_and_its_effect() -> None:
    session = _session()
    run_id = _run(session)
    first = _fact(session, run_id, "anchor.allocation_price", "150", page=1)
    _fact(session, run_id, "issue.lot_size", "20")
    _metric(session, run_id, "30.00", -60)  # in force before the correction
    _fact(session, run_id, "anchor.allocation_price", "105", page=1, supersedes=first)
    _metric(session, run_id, "21.00", 5)  # recalculated after it

    result = compare_runs(session, run_id, None)

    assert [(c.before.value, c.after.value) for c in result.changed if c.before and c.after] == [
        ("150", "105")
    ]
    assert result.changed[0].after is not None
    assert result.changed[0].after.filename == "synthetic-anchor.pdf"
    assert result.changed[0].after.page == 1
    assert result.unchanged == 1  # the lot size
    assert [(m.metric_key, m.before, m.after) for m in result.metrics] == [
        ("valuation.pe_cap_diluted", "30.00", "21.00")
    ]


def test_no_correction_means_nothing_moved() -> None:
    session = _session()
    run_id = _run(session)
    _fact(session, run_id, "issue.lot_size", "20")
    _metric(session, run_id, "30.00", -60)
    result = compare_runs(session, run_id, None)
    assert result.changed == [] and result.metrics == [] and result.unchanged == 1


def test_two_runs_show_changed_new_and_gone_facts() -> None:
    session = _session()
    old, new = _run(session), _run(session)
    _fact(session, old, "issue.lot_size", "20")
    _fact(session, new, "issue.lot_size", "21", page=3)
    _fact(session, old, "risk.factor", "Old risk", text=True)
    _fact(session, new, "business.strength", "A new strength", text=True)

    result = compare_runs(session, new, old)

    assert [(c.field_key, c.before.value, c.after.value) for c in result.changed if c.before and c.after] == [
        ("issue.lot_size", "20", "21")
    ]  # fmt: skip
    assert [c.after.value for c in result.added if c.after] == ["A new strength"]
    assert [c.before.value for c in result.removed if c.before] == ["Old risk"]
    assert result.changed[0].label  # a readable label from the catalogue


def test_compare_endpoint_is_read_only_and_checks_its_runs(client) -> None:  # type: ignore[no-untyped-def]
    services = client.app.state.services
    with services.session_factory() as session:
        run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
        session.add(run)
        session.commit()
        run_id = run.id
    ok = client.get(f"/api/runs/{run_id}/compare")
    assert ok.status_code == 200
    assert ok.json()["changed"] == [] and ok.json()["unchanged"] == 0
    assert (
        client.get(f"/api/runs/{run_id}/compare", params={"base": str(run_id)}).status_code == 422
    )
    missing = client.get(f"/api/runs/{run_id}/compare", params={"base": str(uuid.uuid4())})
    assert missing.status_code == 404


def test_coverage_counts_a_corrected_fact_once() -> None:
    from app.api.facts import run_coverage

    session = _session()
    run_id = _run(session)
    first = _fact(session, run_id, "anchor.allocation_price", "150")
    _fact(session, run_id, "issue.lot_size", "20")
    _fact(session, run_id, "anchor.allocation_price", "105", supersedes=first)
    assert run_coverage(run_id, session).canonical == 2  # not 3: the 150 was replaced
