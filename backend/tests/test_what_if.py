"""Price what-if: same facts, one price changed, nothing saved. Synthetic values only."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.calculations.contracts import CalculationStatus
from app.calculations.what_if import price_what_if
from app.db import Base, make_engine
from app.models import (
    Confidentiality,
    Document,
    DocumentType,
    Evidence,
    EvidenceOrigin,
    ExtractedField,
    ExtractionMethod,
    FieldRole,
    Metric,
    Run,
    RunStatus,
    ValidationStatus,
)

RECORDS = (
    ("capital.pre_offer_shares", "1000000", "shares"),
    ("issue.fresh_issue_shares", "200000", "shares"),
    ("capital.post_offer_shares", "1200000", "shares"),
    ("issue.price_band_low", "100", "INR_per_share"),
    ("issue.price_band_high", "110", "INR_per_share"),
)


def _run(session: Session) -> uuid.UUID:
    run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
    document = Document(
        id=uuid.uuid4(),
        filename="synthetic-rhp.pdf",
        doc_type=DocumentType.RHP,
        classification_method="manual",
        content_type="application/pdf",
        size_bytes=1,
        sha256="b" * 64,
        confidentiality=Confidentiality.PUBLIC,
        is_synthetic=True,
        storage_key="synthetic/rhp.pdf",
    )
    session.add_all([run, document])
    session.flush()
    for index, (key, value, unit) in enumerate(RECORDS):
        evidence_id = f"ev_whatif_{index}"
        session.add(
            Evidence(
                id=evidence_id,
                document_id=document.id,
                document_sha256=document.sha256,
                page_number=1,
                bbox=[0, 0, 1, 1],
                text=value,
                method=ExtractionMethod.NATIVE_TEXT,
                origin=EvidenceOrigin.EXTRACTION,
            )
        )
        session.add(
            ExtractedField(
                run_id=run.id,
                document_id=document.id,
                field_key=key,
                role=FieldRole.CANONICAL,
                raw_value=value,
                value_decimal=Decimal(value),
                value_decimal_exact=value,
                original_value=Decimal(value),
                original_value_exact=value,
                original_unit=unit,
                normalized_unit=unit,
                evidence_id=evidence_id,
                method=ExtractionMethod.NATIVE_TEXT,
                validation_status=ValidationStatus.VALID,
                entity="issuer",
            )
        )
    session.flush()
    return run.id


def _session() -> Session:
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine, expire_on_commit=False)


def test_a_price_inside_the_band_recomputes_market_cap_with_the_engine() -> None:
    session = _session()
    run_id = _run(session)
    result = price_what_if(session, run_id, Decimal("105"))
    assert result.floor == Decimal("100") and result.cap == Decimal("110")
    assert result.market_cap is not None
    assert result.market_cap.status == CalculationStatus.COMPUTED
    assert result.market_cap.value == Decimal("12.60")  # 1,200,000 shares x 105 = 12.60 crore


def test_no_price_means_the_top_of_the_band() -> None:
    session = _session()
    run_id = _run(session)
    result = price_what_if(session, run_id, None)
    assert result.price == Decimal("110")
    assert result.market_cap is not None and result.market_cap.value == Decimal("13.20")


def test_a_price_below_the_band_moves_the_floor_and_stays_valid() -> None:
    session = _session()
    run_id = _run(session)
    result = price_what_if(session, run_id, Decimal("90"))
    assert result.market_cap is not None
    assert result.market_cap.value == Decimal("10.80")


def test_a_what_if_saves_nothing_and_leaves_the_facts_alone() -> None:
    session = _session()
    run_id = _run(session)
    price_what_if(session, run_id, Decimal("105"))
    assert session.scalar(select(func.count()).select_from(Metric)) == 0
    cap = session.scalar(
        select(ExtractedField.value_decimal_exact).where(
            ExtractedField.field_key == "issue.price_band_high"
        )
    )
    assert cap == "110"


def test_a_run_without_a_price_band_says_so() -> None:
    session = _session()
    run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
    session.add(run)
    session.flush()
    result = price_what_if(session, run.id, Decimal("105"))
    assert result.blocked == "the run has no single price band"
    assert result.market_cap is None


def test_what_if_endpoint_is_read_only_and_checks_its_input(client) -> None:  # type: ignore[no-untyped-def]
    services = client.app.state.services
    with services.session_factory() as session:
        run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
        session.add(run)
        session.commit()
        run_id = run.id
    ok = client.get(f"/api/runs/{run_id}/what-if", params={"price": "105"})
    assert ok.status_code == 200
    assert ok.json()["saved"] is False and ok.json()["blocked"]
    assert client.get(f"/api/runs/{run_id}/what-if", params={"price": "-1"}).status_code == 422
    assert client.get(f"/api/runs/{uuid.uuid4()}/what-if", params={"price": "1"}).status_code == 404
