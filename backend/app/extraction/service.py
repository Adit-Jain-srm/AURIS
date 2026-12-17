"""Run field extraction for a run: read each document, extract, check, reconcile, store.

Everything an extractor reports is kept as a CANDIDATE row (what one document says, with its
evidence). Reconciliation then writes CANONICAL rows (the chosen reading of each fact) that
point back at the candidate they came from, and EXCEPTION rows for everything a person must
look at. Candidates are never edited or deleted by later steps: corrections become new rows.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.extraction import EXTRACTION_VERSION
from app.extraction.base import ExtractionOutput
from app.extraction.catalog import get_spec, mandatory_specs
from app.extraction.context import DocumentContext
from app.extraction.contract import (
    WORKER_OUTPUT_SCHEMA,
    CandidateRecord,
    FallbackRecord,
    NoteRecord,
    WorkerOutput,
)
from app.extraction.extractors.ad import PriceBandAdExtractor
from app.extraction.extractors.anchor import AnchorExtractor
from app.extraction.extractors.cme import CmeExtractor
from app.extraction.extractors.nse import NseExtractor
from app.extraction.extractors.policy import PolicyExtractor
from app.extraction.extractors.rating import RatingExtractor
from app.extraction.extractors.rhp import RhpExtractor
from app.extraction.findings import Finding
from app.extraction.pages import EvidenceRef, Segment
from app.extraction.reconcile import reconcile
from app.extraction.slides import SlideContext
from app.extraction.types import Candidate
from app.extraction.validate import run_checks
from app.extraction.verify import assess_documents, verify
from app.ingestion.evidence import stable_evidence_id
from app.models import (
    Document,
    DocumentPage,
    DocumentStatus,
    DocumentType,
    Evidence,
    EvidenceOrigin,
    ExceptionKind,
    ExceptionStatus,
    ExtractedField,
    ExtractionMethod,
    FieldRole,
    Metric,
    MetricStatus,
    PageKind,
    PolicyTest,
    ReviewEvent,
    ReviewException,
    Run,
    Severity,
    ValidationStatus,
)
from app.storage import ObjectStore

logger = logging.getLogger(__name__)

EXTRACTORS: dict[DocumentType, Any] = {
    DocumentType.RHP: RhpExtractor(),
    DocumentType.PRICE_BAND_AD: PriceBandAdExtractor(),
    DocumentType.MARKET_SNAPSHOT: NseExtractor(),
    DocumentType.ANCHOR_LETTER: AnchorExtractor(),
    DocumentType.RATING_RATIONALE: RatingExtractor(),
    DocumentType.INVESTMENT_POLICY: PolicyExtractor(),
    DocumentType.CME_EXPOSURE: CmeExtractor(),
}
_PPTX = "presentationml.presentation"

# A fallback reads a document the rule-based extractor struggled with and returns extra
# readings (always needs_review) plus a record of every request it was asked to make.
FallbackHook = Callable[
    [Document, "DocumentContext | SlideContext", ExtractionOutput],
    tuple[list[CandidateRecord], list[FallbackRecord]],
]


def extractor_versions() -> dict[str, str]:
    return {doc_type.value: str(extractor.name) for doc_type, extractor in EXTRACTORS.items()}


def jsonable(value: Any) -> Any:
    """Make a value safe for a JSON column (Decimal, dates and sets become text/lists)."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [jsonable(v) for v in value]
    return value


# --------------------------------------------------------------------------- loading


def load_context(
    session: Session, store: ObjectStore, settings: Settings, document: Document
) -> DocumentContext | SlideContext:
    """Open a registered document for extraction, with its scan text and chapters from the DB."""
    data = store.get(document.storage_key)
    if document.content_type.endswith(_PPTX):
        return SlideContext.from_bytes(
            data, filename=document.filename, document_sha256=document.sha256
        )
    kinds = {
        p.page_number: p.kind
        for p in session.execute(
            select(DocumentPage.page_number, DocumentPage.kind).where(
                DocumentPage.document_id == document.id
            )
        )
    }
    segments: dict[int, list[Segment]] = {}
    scanned = [n for n, kind in kinds.items() if kind == PageKind.SCANNED]
    if scanned:
        rows = session.execute(
            select(Evidence).where(
                Evidence.document_id == document.id,
                Evidence.method == ExtractionMethod.OCR,
                Evidence.origin == EvidenceOrigin.INGESTION,  # never our own earlier output
                Evidence.page_number.in_(scanned),
            )
        )
        for (evidence,) in rows:
            box = (evidence.bbox[0], evidence.bbox[1], evidence.bbox[2], evidence.bbox[3])
            segments.setdefault(evidence.page_number, []).append(
                Segment(evidence.text, box, evidence.confidence or 0.0, evidence.id)
            )
    return DocumentContext.from_bytes(
        data,
        document_sha256=document.sha256,
        filename=document.filename,
        settings=settings,
        ocr_segments=segments,
        page_kinds=kinds,
        sections=list(document.toc or []),
    )


# --------------------------------------------------------------------------- persistence


def _evidence_id(session: Session, document: Document, ref: EvidenceRef, seen: set[str]) -> str:
    if ref.existing_id:
        return ref.existing_id
    evidence_id = stable_evidence_id(document.sha256, ref.page, ref.bbox, ref.method, ref.text)
    if evidence_id not in seen:
        seen.add(evidence_id)
        if session.get(Evidence, evidence_id) is None:
            session.add(
                Evidence(
                    id=evidence_id,
                    document_id=document.id,
                    document_sha256=document.sha256,
                    page_number=ref.page,
                    bbox=list(ref.bbox),
                    text=ref.text,
                    method=ref.method,
                    confidence=ref.confidence,
                    origin=EvidenceOrigin.EXTRACTION,
                )
            )
    return evidence_id


def _field_row(
    run_id: uuid.UUID,
    document: Document,
    c: Candidate,
    role: FieldRole,
    evidence_id: str,
) -> ExtractedField:
    value, unit = c.normalized()
    is_text = isinstance(value, str)
    is_date = isinstance(value, date) and not isinstance(value, datetime)
    spec = get_spec(c.field_key)
    return ExtractedField(
        id=uuid.uuid4(),
        run_id=run_id,
        document_id=document.id,
        field_key=c.field_key,
        role=role,
        raw_value=c.raw or "",
        value_text=(
            value
            if is_text
            else (value.isoformat() if isinstance(value, date | datetime) else None)
        ),
        value_decimal=value if isinstance(value, Decimal) else None,
        value_decimal_exact=str(value) if isinstance(value, Decimal) else None,
        original_unit=c.unit.value,
        normalized_unit=unit.value,
        period=c.period.label if c.period else None,
        accounting_basis=c.basis,
        evidence_id=evidence_id,
        method=c.evidence.method,
        confidence=c.confidence,
        validation_status=c.status,
        entity=c.entity,
        extractor=c.extractor,
        period_start=c.period.start if c.period else None,
        period_end=c.period.end if c.period else None,
        period_months=c.period.months if c.period else None,
        original_value=c.value if isinstance(c.value, Decimal) else None,
        original_value_exact=str(c.value) if isinstance(c.value, Decimal) else None,
        value_date=value if is_date else None,
        page_number=c.evidence.page,
        source_priority=spec.priority_of(c.source_type),
        details=jsonable({**c.details, "evidence_text": c.evidence.text[:300]}),
    )


@dataclass
class ExtractionResult:
    documents: list[dict[str, Any]] = field(default_factory=list)
    candidates: int = 0
    canonical: int = 0
    needs_review: int = 0
    exceptions: dict[str, int] = field(default_factory=dict)
    mandatory_total: int = 0
    mandatory_found: int = 0
    mandatory_missing: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    workers: dict[str, int] = field(default_factory=dict)

    def as_manifest(self) -> dict[str, Any]:
        return {
            "extraction_version": EXTRACTION_VERSION,
            "extractors": extractor_versions(),
            "documents": self.documents,
            "candidates": self.candidates,
            "canonical_facts": self.canonical,
            "facts_needing_review": self.needs_review,
            "exceptions_by_severity": self.exceptions,
            "mandatory_fields": {
                "total": self.mandatory_total,
                "found": self.mandatory_found,
                "missing": self.mandatory_missing,
            },
            "notes": self.notes,
            "workers": self.workers,
            "worker_contract": WORKER_OUTPUT_SCHEMA,
        }


WORKER_FAMILY: dict[DocumentType, str] = {
    DocumentType.RHP: "rhp",
    DocumentType.PRICE_BAND_AD: "offer_ads",
    DocumentType.MARKET_SNAPSHOT: "market",
    DocumentType.ANCHOR_LETTER: "anchor",
    DocumentType.RATING_RATIONALE: "rating",
    DocumentType.INVESTMENT_POLICY: "policy",
    DocumentType.CME_EXPOSURE: "exposure",
}


def worker_family(doc_type: DocumentType) -> str:
    return WORKER_FAMILY.get(doc_type, "unsupported")


def extract_document(
    session: Session,
    store: ObjectStore,
    settings: Settings,
    document_id: uuid.UUID,
    *,
    fallback: FallbackHook | None = None,
) -> WorkerOutput:
    """One extraction worker: read ONE document into typed candidates. Writes nothing.

    The result is validated against the worker contract (`app.extraction.contract`) before it
    is returned, so the aggregator only ever sees well-formed, catalogued, cited readings.
    """
    started = time.monotonic()
    document = session.get(Document, document_id)
    if document is None:
        return WorkerOutput(
            worker="unsupported",
            document_id=str(document_id),
            filename="?",
            doc_type=DocumentType.OTHER,
            status="skipped",
            status_detail="document not found",
        )
    extractor = EXTRACTORS.get(document.doc_type)
    base: dict[str, Any] = {
        "worker": worker_family(document.doc_type),
        "document_id": str(document.id),
        "filename": document.filename,
        "doc_type": document.doc_type,
        "extractor": getattr(extractor, "name", None),
    }
    if extractor is None:
        return WorkerOutput(
            **base, status="skipped", status_detail="no extractor for this document type"
        )
    if document.status != DocumentStatus.EXTRACTED:
        return WorkerOutput(
            **base, status="skipped", status_detail=f"not read yet ({document.status.value})"
        )
    try:
        context = load_context(session, store, settings, document)
        try:
            output = extractor.extract(context)
            for candidate in output.candidates:
                candidate.document_ref = document.filename
            records = [CandidateRecord.of(c) for c in output.candidates]
            notes = [NoteRecord.of(n) for n in output.notes]
            requests: list[FallbackRecord] = []
            if fallback is not None:
                extra, requests = fallback(document, context, output)
                records.extend(extra)
        finally:
            context.close()
    except Exception as exc:
        logger.exception("extractor failed on %s", document.id)
        return WorkerOutput(
            **base,
            status="error",
            status_detail=f"extraction error: {type(exc).__name__}",
            error=f"{type(exc).__name__}: {exc}"[:500],
            duration_ms=int((time.monotonic() - started) * 1000),
        )
    return WorkerOutput(
        **base,
        status="extracted",
        candidates=records,
        notes=notes,
        fallback=requests,
        duration_ms=int((time.monotonic() - started) * 1000),
    )


def aggregate_outputs(
    session: Session,
    settings: Settings,
    run_id: uuid.UUID,
    outputs: list[WorkerOutput],
) -> ExtractionResult:
    """Check, reconcile and store the workers' outputs for one run, replacing earlier results."""
    result = ExtractionResult()
    # Re-running a run replaces its derived facts. (Reviewer decisions live in review_events,
    # which are append-only and never touched here.)
    # Lock in the same order as refresh_run_metrics so an in-flight calculation
    # cannot publish a fresh result against rows this transaction replaces.
    session.execute(select(Run.id).where(Run.id == run_id).with_for_update())
    # Reviewer decisions point at this run's facts and exceptions. Replacing them would
    # silently discard the review (and break the events' references): start a new run instead.
    reviewed = session.scalar(select(ReviewEvent.id).where(ReviewEvent.run_id == run_id).limit(1))
    if reviewed is not None:
        raise ReviewedRunError(
            "this run has reviewer decisions; its facts cannot be replaced. Start a new run."
        )
    session.execute(
        update(Metric)
        .where(Metric.run_id == run_id, Metric.snapshot_hash.is_not(None))
        .values(status=MetricStatus.STALE, freshness_status="stale")
    )
    session.execute(delete(ReviewException).where(ReviewException.run_id == run_id))
    session.execute(
        delete(ExtractedField)
        .where(ExtractedField.run_id == run_id, ExtractedField.role == FieldRole.CANONICAL)
        .execution_options(synchronize_session=False)
    )
    session.execute(delete(ExtractedField).where(ExtractedField.run_id == run_id))

    candidates: list[Candidate] = []
    owner: list[Document] = []
    errors: list[Finding] = []
    uploaded: set[DocumentType] = set()
    run_documents: list[Document] = []
    for output in sorted(outputs, key=lambda o: (o.filename, o.document_id)):
        info: dict[str, Any] = {
            "document_id": output.document_id,
            "filename": output.filename,
            "doc_type": output.doc_type.value,
            "worker": output.worker,
            "extractor": output.extractor,
            "status": output.status if output.status != "skipped" else output.status_detail,
            "duration_ms": output.duration_ms,
        }
        if output.status == "error":
            info["status"] = output.status_detail
            errors.append(
                Finding(
                    ExceptionKind.EXTRACTION_ERROR,
                    Severity.CRITICAL,
                    f"Could not extract from {output.filename}",
                    output.error or output.status_detail,
                    None,
                )
            )
        document = session.get(Document, uuid.UUID(output.document_id))
        if document is not None:
            run_documents.append(document)
        if output.status == "extracted" and document is not None:
            uploaded.add(document.doc_type)
            for record in output.candidates:
                candidates.append(record.to_candidate())
                owner.append(document)
            info.update(
                candidates=len(output.candidates),
                not_found=[n.message for n in output.notes if n.kind == "not_found"],
                skipped=[n.message for n in output.notes if n.kind != "not_found"],
                fallback=[r.model_dump() for r in output.fallback],
            )
        result.documents.append(info)

    # Document authority first: a superseded version's readings must not compete.
    document_findings = assess_documents(run_documents, candidates, owner, settings)
    as_of = settings.appraisal_as_of
    reconciled = reconcile(
        candidates,
        uploaded_types=uploaded,
        as_of=as_of,
        max_snapshot_age=timedelta(hours=settings.snapshot_max_age_hours),
    )
    findings = [
        *errors,
        *document_findings,
        *run_checks(candidates),
        *reconciled.findings,
        *verify(session, settings, candidates, owner, reconciled.facts),
    ]
    if as_of is None:
        result.notes.append("No appraisal time is set, so snapshot staleness was not checked.")
    result.workers = dict(Counter(o.worker for o in outputs))

    # ---- store candidates
    seen: set[str] = set()
    row_ids: list[uuid.UUID] = []
    candidate_rows: list[ExtractedField] = []
    evidence_ids: list[str] = []
    for candidate, document in zip(candidates, owner, strict=True):
        evidence_id = _evidence_id(session, document, candidate.evidence, seen)
        row = _field_row(run_id, document, candidate, FieldRole.CANDIDATE, evidence_id)
        candidate_rows.append(row)
        row_ids.append(row.id)
        evidence_ids.append(evidence_id)
    session.add_all(candidate_rows)
    session.flush()

    # ---- store canonical facts
    for fact in reconciled.facts:
        source = candidates[fact.candidate]
        canon = _field_row(
            run_id, owner[fact.candidate], source, FieldRole.CANONICAL, evidence_ids[fact.candidate]
        )
        canon.validation_status = fact.status
        canon.selected_candidate_id = row_ids[fact.candidate]
        canon.details = jsonable(
            {
                **(canon.details or {}),
                "supporting": [str(row_ids[i]) for i in fact.supporting],
                "competing": [str(row_ids[i]) for i in fact.competing],
                "source_tier": fact.tier,
                "note": fact.note,
            }
        )
        session.add(canon)
        if fact.status == ValidationStatus.NEEDS_REVIEW:
            result.needs_review += 1
    result.candidates = len(candidates)
    result.canonical = len(reconciled.facts)

    # ---- store exceptions
    for finding in findings:
        ids = [row_ids[i] for i in finding.candidates if 0 <= i < len(row_ids)]
        evidence = list(
            dict.fromkeys(evidence_ids[i] for i in finding.candidates if 0 <= i < len(evidence_ids))
        )
        session.add(
            ReviewException(
                id=uuid.uuid4(),
                run_id=run_id,
                kind=finding.kind,
                severity=finding.severity,
                status=ExceptionStatus.OPEN,
                field_key=finding.field_key,
                title=finding.title[:256],
                detail=finding.detail,
                evidence_ids=evidence,
                candidate_ids=[str(i) for i in ids],
                details=jsonable(finding.data) or None,
            )
        )
    result.exceptions = dict(Counter(f.severity.value for f in findings))

    # ---- mandatory-field coverage
    found_keys = {candidates[f.candidate].field_key for f in reconciled.facts}
    required = mandatory_specs()
    result.mandatory_total = len(required)
    result.mandatory_found = sum(1 for spec in required if spec.key in found_keys)
    result.mandatory_missing = sorted(spec.key for spec in required if spec.key not in found_keys)
    session.flush()
    # Policy rules already evaluated for this run are re-evaluated on the new facts, which also
    # re-raises their uncertain-outcome exceptions (deleted above with the others).
    if session.scalar(select(PolicyTest.id).where(PolicyTest.run_id == run_id).limit(1)):
        from app.review.policy import evaluate_policies

        evaluate_policies(session, run_id)
    return result


class ReviewedRunError(RuntimeError):
    """A run with reviewer decisions cannot have its extracted facts replaced."""


def run_field_extraction(
    session: Session,
    store: ObjectStore,
    settings: Settings,
    run_id: uuid.UUID,
    document_ids: list[uuid.UUID],
    *,
    fallback: FallbackHook | None = None,
) -> ExtractionResult:
    """Extract, check and reconcile for one run, one document after another.

    The workflow runs the same two steps with one worker per document in parallel
    (`app.workflow.graph`); this sequential form is for scripts and tests.
    """
    outputs = [
        extract_document(session, store, settings, document_id, fallback=fallback)
        for document_id in document_ids
    ]
    return aggregate_outputs(session, settings, run_id, outputs)
