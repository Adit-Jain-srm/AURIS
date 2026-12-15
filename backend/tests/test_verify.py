"""Document authority, redaction, freshness, accounting basis and the share ledger."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from pathlib import Path

from app.config import Settings
from app.db import Base, make_engine, make_session_factory
from app.extraction.extractors.rhp import RhpExtractor
from app.extraction.reconcile import reconcile
from app.extraction.units import Unit
from app.extraction.validate import run_checks
from app.extraction.verify import assess_documents, verify
from app.models import (
    Confidentiality,
    Document,
    DocumentPage,
    DocumentType,
    ExceptionKind,
    OcrStatus,
    PageKind,
    Severity,
    ValidationStatus,
)
from tests.factory import FY26, RHP, num, when

SETTINGS = Settings(_env_file=None)  # type: ignore[call-arg]


def doc(
    name: str,
    doc_type: DocumentType = RHP,
    *,
    dated: date | None = None,
    synthetic: bool = True,
    method: str = "manual",
) -> Document:
    return Document(
        id=uuid.uuid4(),
        filename=name,
        doc_type=doc_type,
        classification_method=method,
        classification_reason="filename mentions 'rhp'" if method != "manual" else None,
        content_type="application/pdf",
        size_bytes=1,
        sha256=uuid.uuid4().hex * 2,
        document_date=dated,
        confidentiality=Confidentiality.INTERNAL,
        is_synthetic=synthetic,
        storage_key="x",
    )


def kinds(findings):  # type: ignore[no-untyped-def]
    return [(f.kind, f.severity) for f in findings]


# --------------------------------------------------------------------------- documents


def test_synthetic_and_real_documents_in_one_run_block_it() -> None:
    a, b = doc("synthetic.pdf"), doc("real.pdf", DocumentType.PRICE_BAND_AD, synthetic=False)
    findings = assess_documents([a, b], [], [], SETTINGS)
    assert (ExceptionKind.DOCUMENT_VALIDITY, Severity.BLOCKING) in kinds(findings)


def test_a_guessed_document_type_must_be_confirmed() -> None:
    findings = assess_documents([doc("x.pdf", method="heuristic")], [], [], SETTINGS)
    assert kinds(findings) == [(ExceptionKind.DOCUMENT_VALIDITY, Severity.CONDITIONAL)]
    assert "not confirmed" in findings[0].title


def test_the_latest_dated_version_wins_and_older_readings_are_kept_as_superseded() -> None:
    old, new = doc("rhp-v1.pdf", dated=date(2026, 9, 1)), doc("rhp-v2.pdf", dated=date(2026, 10, 1))
    candidates = [
        num("issue.price_band_low", "98", Unit.INR_PER_SHARE, document="rhp-v1.pdf"),
        num("issue.price_band_low", "100", Unit.INR_PER_SHARE, document="rhp-v2.pdf"),
    ]
    findings = assess_documents([old, new], candidates, [old, new], SETTINGS)
    assert candidates[0].status == ValidationStatus.SUPERSEDED
    assert candidates[0].details["superseded_by"] == "rhp-v2.pdf"
    assert candidates[1].status == ValidationStatus.VALID
    assert kinds(findings) == [(ExceptionKind.DOCUMENT_VALIDITY, Severity.INFORMATIONAL)]
    # Superseded readings do not compete: one value, no conflict.
    result = reconcile(candidates)
    assert [candidates[f.candidate].value for f in result.facts] == [100]
    assert not [f for f in result.findings if f.kind == ExceptionKind.SOURCE_CONFLICT]


def test_a_version_date_can_come_from_the_document_itself() -> None:
    old, new = doc("a.pdf"), doc("b.pdf")
    candidates = [
        when("issue.rhp_date", date(2026, 9, 1)),
        when("issue.rhp_date", date(2026, 10, 1)),
    ]
    assess_documents([old, new], candidates, [old, new], SETTINGS)
    assert [c.status for c in candidates] == [ValidationStatus.SUPERSEDED, ValidationStatus.VALID]


def test_two_undated_versions_are_never_resolved_by_the_machine() -> None:
    a, b = doc("a.pdf"), doc("b.pdf")
    candidates = [
        num("issue.price_band_low", "98", Unit.INR_PER_SHARE),
        num("issue.price_band_low", "100", Unit.INR_PER_SHARE),
    ]
    findings = assess_documents([a, b], candidates, [a, b], SETTINGS)
    assert (ExceptionKind.DOCUMENT_VALIDITY, Severity.CRITICAL) in kinds(findings)
    assert all(c.status == ValidationStatus.VALID for c in candidates)  # both still compete


def test_a_document_dated_after_the_appraisal_is_a_chronology_problem() -> None:
    settings = Settings(appraisal_as_of=datetime(2026, 10, 1, 9, 0), _env_file=None)  # type: ignore[call-arg]
    findings = assess_documents([doc("x.pdf", dated=date(2026, 10, 5))], [], [], settings)
    assert (ExceptionKind.CHRONOLOGY, Severity.CRITICAL) in kinds(findings)


# --------------------------------------------------------------------------- redaction


def test_a_value_read_at_a_redacted_region_is_flagged(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'v.db'}")
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    document = doc("ad.pdf", DocumentType.PRICE_BAND_AD)
    with factory() as session:
        session.add(document)
        session.add(
            DocumentPage(
                document_id=document.id,
                page_number=1,
                width=595,
                height=842,
                kind=PageKind.SCANNED,
                char_count=0,
                image_coverage=1.0,
                ocr_status=OcrStatus.COMPLETED,
                redacted_regions=[[50.0, 15.0, 200.0, 25.0]],
            )
        )
        session.commit()
        hit = num("issue.price_band_low", "100", Unit.INR_PER_SHARE, DocumentType.PRICE_BAND_AD)
        findings = verify(session, SETTINGS, [hit], [document], [])
    redacted = [f for f in findings if f.kind == ExceptionKind.REDACTED_VALUE]
    assert [f.severity for f in redacted] == [Severity.CRITICAL, Severity.INFORMATIONAL]
    assert redacted[0].candidates == [0]
    assert redacted[1].data["regions"] == [[50.0, 15.0, 200.0, 25.0]]


# --------------------------------------------------------------------------- freshness, basis


def _facts(candidates):  # type: ignore[no-untyped-def]
    return reconcile(candidates).facts


def test_an_old_rating_and_old_exposure_data_are_stale_against_the_bid_date() -> None:
    candidates = [
        when("issue.date_open", date(2026, 10, 13)),
        when("rating.date", date(2025, 6, 1), DocumentType.RATING_RATIONALE),
        when("exposure.as_of", date(2026, 3, 31), DocumentType.CME_EXPOSURE),
    ]
    findings = verify(_NoSession(), SETTINGS, candidates, [doc("x")] * 3, _facts(candidates))
    stale = {f.field_key for f in findings if f.kind == ExceptionKind.STALE_DATA}
    assert stale == {"rating.date", "exposure.as_of"}


def test_a_recent_rating_is_not_stale() -> None:
    candidates = [
        when("issue.date_open", date(2026, 10, 13)),
        when("rating.date", date(2026, 8, 14), DocumentType.RATING_RATIONALE),
    ]
    findings = verify(_NoSession(), SETTINGS, candidates, [doc("x")] * 2, _facts(candidates))
    assert not [f for f in findings if f.kind == ExceptionKind.STALE_DATA]


def test_statements_on_two_bases_are_flagged() -> None:
    a = num("fin.revenue_from_operations", "100", Unit.INR_CRORE, period=FY26)
    b = num("fin.pat", "10", Unit.INR_CRORE, period=FY26)
    a.basis, b.basis = "consolidated_restated", "standalone_restated"
    findings = verify(_NoSession(), SETTINGS, [a, b], [doc("x")] * 2, _facts([a, b]))
    assert (ExceptionKind.BASIS_MISMATCH, Severity.CRITICAL) in kinds(findings)


def test_the_statement_basis_is_read_from_the_page() -> None:
    basis = RhpExtractor.statement_basis
    assert basis("Restated Consolidated Summary Statement of Profit and Loss") == (
        "consolidated_restated",
        "printed on the page",
    )
    assert basis("Summary of restated standalone statement")[0] == "standalone_restated"
    assert basis("Statement of assets")[1].startswith("chapter default")
    both = basis("Restated consolidated ... and standalone statements")
    assert both[1].startswith("ambiguous")


def test_share_ledger_must_balance() -> None:
    candidates = [
        num("capital.pre_offer_shares", "5000000", Unit.SHARES),
        num("issue.fresh_issue_shares", "1000000", Unit.SHARES),
        num("capital.post_offer_shares", "5500000", Unit.SHARES),
    ]
    findings = run_checks(candidates)
    assert any("Share ledger does not balance" in f.title for f in findings)
    candidates[2] = num("capital.post_offer_shares", "6000000", Unit.SHARES)
    assert not any("Share ledger" in f.title for f in run_checks(candidates))


class _NoSession:
    """verify() only queries for redactions; with no documents it never needs a database."""

    def execute(self, *_args: object) -> list[object]:
        return []
