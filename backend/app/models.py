"""Canonical database records (the shared data contracts).

Sprint 0 populates Document, DocumentPage and Evidence. The remaining records
(Run, ExtractedField, Metric, PolicyTest, ReviewException, ReviewEvent) are the
agreed shapes that Sprint 1-2 fill in.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Mapper, mapped_column, relationship

from app.db import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")
# Exact decimal storage for every financial value; never floats.
DecimalType = Numeric(38, 10)


def utcnow() -> datetime:
    return datetime.now(UTC)


def str_enum(enum_cls: type[StrEnum]) -> SAEnum:
    """Store enum *values* as VARCHAR (no native PG enum, so migrations stay simple)."""
    return SAEnum(
        enum_cls,
        native_enum=False,
        length=32,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )


# --------------------------------------------------------------------------- enums


class DocumentType(StrEnum):
    RHP = "rhp"
    ANCHOR_LETTER = "anchor_letter"
    INVESTMENT_POLICY = "investment_policy"
    PRICE_BAND_AD = "price_band_ad"
    MARKET_SNAPSHOT = "market_snapshot"
    RATING_RATIONALE = "rating_rationale"
    CME_EXPOSURE = "cme_exposure"
    TEMPLATE_IPO_WORKING = "template_ipo_working"
    TEMPLATE_IC_NOTE = "template_ic_note"
    OTHER = "other"


class Confidentiality(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class DocumentStatus(StrEnum):
    REGISTERED = "registered"
    EXTRACTING = "extracting"
    EXTRACTED = "extracted"
    UNSUPPORTED = "unsupported"  # registered, but no extractor for this format yet
    FAILED = "failed"


class PageKind(StrEnum):
    NATIVE = "native"
    SCANNED = "scanned"
    EMPTY = "empty"


class OcrStatus(StrEnum):
    NOT_NEEDED = "not_needed"
    COMPLETED = "completed"
    UNAVAILABLE = "unavailable"  # scanned, but no OCR engine installed: needs review
    FAILED = "failed"


class ExtractionMethod(StrEnum):
    NATIVE_TEXT = "native_text"
    OCR = "ocr"
    VISION_LLM = "vision_llm"
    MANUAL = "manual"


class EvidenceOrigin(StrEnum):
    """Who created an evidence record.

    Ingestion records are what the page itself says (a text block, one line of OCR). Extraction
    records are regions the extraction layer cut out to cite a value, such as a whole table
    row. Only ingestion records may be read back as the text of a scanned page: reading
    extraction's own output as scan text would duplicate it on every re-run.
    """

    INGESTION = "ingestion"
    EXTRACTION = "extraction"


class RunStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    INTERRUPTED = "interrupted"  # waiting for a reviewer
    COMPLETED = "completed"
    FAILED = "failed"


class FieldRole(StrEnum):
    CANDIDATE = "candidate"  # raw extraction output; competing values are all kept
    CANONICAL = "canonical"  # the value chosen by source hierarchy or a reviewer


class ValidationStatus(StrEnum):
    UNVALIDATED = "unvalidated"
    VALID = "valid"
    INVALID = "invalid"
    NEEDS_REVIEW = "needs_review"
    # The source prints a blank ([●]) because the value is not fixed yet: not a value, not an error.
    PLACEHOLDER = "placeholder"
    # Read from an older version of a document that a newer upload replaces: kept, never used.
    SUPERSEDED = "superseded"


class MetricStatus(StrEnum):
    COMPUTED = "computed"
    BLOCKED = "blocked"  # missing/invalid/non-comparable inputs
    STALE = "stale"  # an input changed; awaiting recomputation


class PolicyOutcome(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    CONDITIONAL = "conditional"
    MANUAL_REVIEW = "manual_review"


class ExceptionKind(StrEnum):
    MISSING_FIELD = "missing_field"
    SOURCE_CONFLICT = "source_conflict"
    LOW_CONFIDENCE = "low_confidence"
    STALE_DATA = "stale_data"
    UNSUPPORTED_VALUE = "unsupported_value"
    REDACTED_VALUE = "redacted_value"
    CHRONOLOGY = "chronology"
    POLICY_UNCERTAIN = "policy_uncertain"
    EXTRACTION_ERROR = "extraction_error"
    VALIDATION_FAILURE = "validation_failure"  # values that cannot all be true together
    PLACEHOLDER = "placeholder"  # only source is a blank [●]; another source is needed
    # The document itself cannot be relied on as given: a guessed type, an older version,
    # synthetic material mixed with real, a date after the appraisal.
    DOCUMENT_VALIDITY = "document_validity"
    BASIS_MISMATCH = "basis_mismatch"  # statements on different accounting bases
    MODEL_READING = "model_reading"  # value read by the Vision-LLM fallback: confirm it


class Severity(StrEnum):
    BLOCKING = "blocking"
    CRITICAL = "critical"
    CONDITIONAL = "conditional"
    INFORMATIONAL = "informational"


class ExceptionStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    WAIVED = "waived"


class ReviewCaseStatus(StrEnum):
    OPEN = "open"
    IN_REVIEW = "in_review"
    CLOSED = "closed"


class ReviewDisposition(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CORRECTED = "corrected"
    REJECTED = "rejected"
    WAIVED = "waived"


class ReviewAction(StrEnum):
    CORRECT = "correct"
    CONFIRM = "confirm"
    WAIVE = "waive"
    COMMENT = "comment"
    APPROVE = "approve"
    REJECT = "reject"
    # Maker-checker and release (Sprint 2).
    SUBMIT = "submit"  # the maker hands a reviewed run to a checker
    RELEASE = "release"  # the final package is released after an authorised approval
    DETERMINE = "determine"  # a person records the outcome of a policy rule
    RESUME = "resume"  # a person resumes an interrupted workflow


class SignOffStage(StrEnum):
    MAKER = "maker"
    CHECKER = "checker"
    RELEASE = "release"


class SignOffStatus(StrEnum):
    ACTIVE = "active"
    REJECTED = "rejected"  # a checker sent the maker's submission back
    INVALIDATED = "invalidated"  # something it covered changed after it was given
    SUPERSEDED = "superseded"  # a newer submission replaced it


class FreshnessStatus(StrEnum):
    FRESH = "fresh"
    STALE = "stale"


# --------------------------------------------------------------------------- documents


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    filename: Mapped[str] = mapped_column(String(512))
    doc_type: Mapped[DocumentType] = mapped_column(str_enum(DocumentType))
    classification_method: Mapped[str] = mapped_column(String(16))  # manual | heuristic
    classification_confidence: Mapped[float | None] = mapped_column(Float)
    classification_reason: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(String(128))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    version_label: Mapped[str | None] = mapped_column(String(64))
    document_date: Mapped[date | None] = mapped_column(Date)
    owner: Mapped[str | None] = mapped_column(String(128))
    confidentiality: Mapped[Confidentiality] = mapped_column(str_enum(Confidentiality))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    storage_key: Mapped[str] = mapped_column(String(1024))
    page_count: Mapped[int | None] = mapped_column(Integer)
    toc: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType)
    status: Mapped[DocumentStatus] = mapped_column(
        str_enum(DocumentStatus), default=DocumentStatus.REGISTERED
    )
    status_detail: Mapped[str | None] = mapped_column(Text)
    extractor_version: Mapped[str | None] = mapped_column(String(32))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    pages: Mapped[list[DocumentPage]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="DocumentPage.page_number",
    )


class DocumentPage(Base):
    __tablename__ = "document_pages"
    __table_args__ = (UniqueConstraint("document_id", "page_number"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    # 1-based physical page index in the original PDF (what a viewer's page box shows).
    page_number: Mapped[int] = mapped_column(Integer)
    # Printed page label if the PDF defines one (e.g. "iv", "123").
    page_label: Mapped[str | None] = mapped_column(String(32))
    width: Mapped[float] = mapped_column(Float)  # PDF points
    height: Mapped[float] = mapped_column(Float)
    kind: Mapped[PageKind] = mapped_column(str_enum(PageKind))
    char_count: Mapped[int] = mapped_column(Integer)
    image_coverage: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text, default="")
    section_path: Mapped[list[str] | None] = mapped_column(JSONType)
    ocr_status: Mapped[OcrStatus] = mapped_column(str_enum(OcrStatus))
    ocr_engine: Mapped[str | None] = mapped_column(String(64))
    redacted_regions: Mapped[list[list[float]] | None] = mapped_column(JSONType)

    document: Mapped[Document] = relationship(back_populates="pages")


class Evidence(Base):
    """An immutable, citable region of a source page."""

    __tablename__ = "evidence"
    __table_args__ = (Index("ix_evidence_document_page", "document_id", "page_number"),)

    # Deterministic id: same document + page + region + text always gives the same id.
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    document_sha256: Mapped[str] = mapped_column(String(64))
    page_number: Mapped[int] = mapped_column(Integer)
    bbox: Mapped[list[float]] = mapped_column(JSONType)  # [x0, y0, x1, y1] in PDF points
    text: Mapped[str] = mapped_column(Text)
    method: Mapped[ExtractionMethod] = mapped_column(str_enum(ExtractionMethod))
    confidence: Mapped[float | None] = mapped_column(Float)  # None for a native text layer
    origin: Mapped[EvidenceOrigin] = mapped_column(
        str_enum(EvidenceOrigin), default=EvidenceOrigin.INGESTION, server_default="ingestion"
    )
    crop_key: Mapped[str | None] = mapped_column(String(1024))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# --------------------------------------------------------------------------- runs and facts


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    status: Mapped[RunStatus] = mapped_column(str_enum(RunStatus), default=RunStatus.CREATED)
    thread_id: Mapped[str] = mapped_column(String(64))  # LangGraph checkpoint thread
    document_ids: Mapped[list[str]] = mapped_column(JSONType)
    manifest: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExtractedField(Base):
    __tablename__ = "extracted_fields"
    __table_args__ = (Index("ix_fields_run_key", "run_id", "role", "field_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("documents.id"))
    field_key: Mapped[str] = mapped_column(String(128))
    role: Mapped[FieldRole] = mapped_column(str_enum(FieldRole))
    raw_value: Mapped[str] = mapped_column(Text)
    value_text: Mapped[str | None] = mapped_column(Text)
    value_decimal: Mapped[Decimal | None] = mapped_column(DecimalType)
    # Exact strings are canonical calculation inputs; Numeric remains a compatibility view.
    value_decimal_exact: Mapped[str | None] = mapped_column(Text)
    original_unit: Mapped[str | None] = mapped_column(String(32))
    normalized_unit: Mapped[str | None] = mapped_column(String(32))
    period: Mapped[str | None] = mapped_column(String(64))
    accounting_basis: Mapped[str | None] = mapped_column(String(32))
    evidence_id: Mapped[str | None] = mapped_column(ForeignKey("evidence.id"))
    method: Mapped[ExtractionMethod] = mapped_column(str_enum(ExtractionMethod))
    confidence: Mapped[float | None] = mapped_column(Float)
    validation_status: Mapped[ValidationStatus] = mapped_column(
        str_enum(ValidationStatus), default=ValidationStatus.UNVALIDATED
    )
    # A reviewer correction is a new row pointing at the row it replaces.
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("extracted_fields.id"))
    # Who/what the value is about when it is not the issuer itself (a peer, an anchor investor).
    entity: Mapped[str | None] = mapped_column(String(256))
    extractor: Mapped[str | None] = mapped_column(String(64))  # name + version
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    period_months: Mapped[int | None] = mapped_column(Integer)  # 12 = full year, 3 = stub quarter
    # value_decimal is in the normalized unit; this is the number as printed, in original_unit.
    original_value: Mapped[Decimal | None] = mapped_column(DecimalType)
    original_value_exact: Mapped[str | None] = mapped_column(Text)
    value_date: Mapped[date | None] = mapped_column(Date)
    page_number: Mapped[int | None] = mapped_column(Integer)
    source_priority: Mapped[int | None] = mapped_column(Integer)  # 1 = most authoritative
    # On a canonical row: the candidate it was chosen from.
    selected_candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("extracted_fields.id", name="fk_extracted_fields_selected_candidate")
    )
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Metric(Base):
    __tablename__ = "metrics"
    __table_args__ = (
        UniqueConstraint("run_id", "metric_key", "snapshot_hash", name="uq_metrics_snapshot"),
        UniqueConstraint("run_id", "metric_key", "revision", name="uq_metrics_revision"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    metric_key: Mapped[str] = mapped_column(String(128))
    value: Mapped[Decimal | None] = mapped_column(DecimalType)
    unit: Mapped[str | None] = mapped_column(String(32))
    formula: Mapped[str] = mapped_column(Text)
    # Lineage: [{"field_id": ..., "field_key": ..., "value": "..."}]
    inputs: Mapped[list[dict[str, Any]]] = mapped_column(JSONType)
    status: Mapped[MetricStatus] = mapped_column(str_enum(MetricStatus))
    blocked_reason: Mapped[str | None] = mapped_column(Text)
    engine_version: Mapped[str] = mapped_column(String(32))
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Exact, versioned result contract. Legacy Numeric/status columns remain projections.
    exact_value: Mapped[str | None] = mapped_column(Text)
    formula_id: Mapped[str | None] = mapped_column(String(128))
    formula_version: Mapped[str | None] = mapped_column(String(32))
    calculation_status: Mapped[str | None] = mapped_column(String(32))
    freshness_status: Mapped[str | None] = mapped_column(String(16))
    snapshot_hash: Mapped[str | None] = mapped_column(String(64))
    revision: Mapped[int | None] = mapped_column(Integer)
    result_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONType)

    @property
    def warnings(self) -> list[str]:
        return list((self.result_payload or {}).get("warnings", []))

    @property
    def validation_issues(self) -> list[dict[str, Any]]:
        return list((self.result_payload or {}).get("validation_issues", []))

    @property
    def blocking_reasons(self) -> list[str]:
        return list((self.result_payload or {}).get("blocking_reasons", []))

    @property
    def lineage(self) -> list[dict[str, Any]]:
        return list(self.inputs or [])


class PolicyTest(Base):
    __tablename__ = "policy_tests"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    rule_id: Mapped[str] = mapped_column(String(16))
    rule_version: Mapped[str] = mapped_column(String(32))
    clause: Mapped[str] = mapped_column(Text)
    operator: Mapped[str] = mapped_column(String(16))
    threshold: Mapped[str] = mapped_column(Text)  # kept as text: may be "BBB-" or "2000"
    actual_value: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[PolicyOutcome] = mapped_column(str_enum(PolicyOutcome))
    evidence_ids: Mapped[list[str]] = mapped_column(JSONType, default=list)
    metric_ids: Mapped[list[str]] = mapped_column(JSONType, default=list)
    explanation: Mapped[str] = mapped_column(Text)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # "engine" (the conservative evaluator) or "reviewer" (a recorded human determination).
    source: Mapped[str] = mapped_column(String(16), default="engine", server_default="engine")
    actor: Mapped[str | None] = mapped_column(String(128))
    # A reviewer determination points at the engine evaluation it decides.
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("policy_tests.id", name="fk_policy_tests_supersedes")
    )
    # Stale once any input it was evaluated on changes; never deleted.
    freshness_status: Mapped[str] = mapped_column(
        String(16), default=FreshnessStatus.FRESH.value, server_default="fresh"
    )
    input_hash: Mapped[str | None] = mapped_column(String(64))
    inputs: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType)


class PolicyEvaluationBatch(Base):
    """Historical machine-only evaluation payload; not a human review or live decision."""

    __tablename__ = "policy_evaluation_batches"
    __table_args__ = (
        UniqueConstraint("run_id", "request_hash", name="uq_policy_evaluation_batch_request"),
        UniqueConstraint("id", "run_id", name="uq_policy_evaluation_batch_id_run"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("runs.id", name="policy_evaluation_batches_run_id_fkey", ondelete="RESTRICT")
    )
    request_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[str] = mapped_column(Text)


class ReviewCase(Base):
    """Durable review projection with an immutable, self-contained anchor packet."""

    __tablename__ = "review_cases"
    __table_args__ = (
        UniqueConstraint("run_id", "target_key", name="uq_review_cases_run_target"),
        UniqueConstraint("id", "run_id", name="uq_review_cases_id_run"),
        ForeignKeyConstraint(
            ["policy_batch_id", "run_id"],
            ["policy_evaluation_batches.id", "policy_evaluation_batches.run_id"],
            name="review_cases_policy_batch_run_fkey",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(target_kind = 'finding' AND finding_id IS NOT NULL AND fact_id IS NULL "
            "AND policy_batch_id IS NULL) OR "
            "(target_kind = 'fact' AND finding_id IS NULL AND fact_id IS NOT NULL "
            "AND policy_batch_id IS NULL) OR "
            "(target_kind = 'policy_evaluation' AND finding_id IS NULL AND fact_id IS NULL "
            "AND policy_batch_id IS NOT NULL)",
            name="ck_review_cases_target_shape",
        ),
        CheckConstraint(
            "status IN ('open', 'in_review', 'closed')",
            name="ck_review_cases_status",
        ),
        CheckConstraint(
            "disposition IN ('pending', 'confirmed', 'corrected', 'rejected', 'waived')",
            name="ck_review_cases_disposition",
        ),
        CheckConstraint("revision >= 0", name="ck_review_cases_revision_nonnegative"),
        CheckConstraint("length(generation_sha256) = 64", name="ck_review_cases_generation_hash"),
        CheckConstraint("length(anchor_sha256) = 64", name="ck_review_cases_anchor_hash"),
        Index("ix_review_cases_run_status", "run_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("runs.id", name="review_cases_run_id_fkey", ondelete="RESTRICT")
    )
    target_kind: Mapped[str] = mapped_column(String(32))
    target_key: Mapped[str] = mapped_column(String(64))
    generation_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    generation_sha256: Mapped[str] = mapped_column(String(64))
    finding_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    fact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    policy_batch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    anchor_schema_version: Mapped[str] = mapped_column(String(64))
    anchor_payload: Mapped[str] = mapped_column(Text)
    anchor_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[ReviewCaseStatus] = mapped_column(
        str_enum(ReviewCaseStatus), default=ReviewCaseStatus.OPEN
    )
    disposition: Mapped[ReviewDisposition] = mapped_column(
        str_enum(ReviewDisposition), default=ReviewDisposition.PENDING
    )
    revision: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ReviewException(Base):
    __tablename__ = "exceptions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    kind: Mapped[ExceptionKind] = mapped_column(str_enum(ExceptionKind))
    severity: Mapped[Severity] = mapped_column(str_enum(Severity))
    status: Mapped[ExceptionStatus] = mapped_column(
        str_enum(ExceptionStatus), default=ExceptionStatus.OPEN
    )
    field_key: Mapped[str | None] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(256))
    detail: Mapped[str] = mapped_column(Text)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONType, default=list)
    # The competing / affected extracted-field rows, so a reviewer can compare them.
    candidate_ids: Mapped[list[str]] = mapped_column(JSONType, default=list)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewEvent(Base):
    """Append-only audit record of every human decision. Never updated or deleted."""

    __tablename__ = "review_events"
    __table_args__ = (
        UniqueConstraint("review_case_id", "case_revision", name="uq_review_events_case_revision"),
        ForeignKeyConstraint(
            ["review_case_id", "run_id"],
            ["review_cases.id", "review_cases.run_id"],
            name="review_events_case_run_fkey",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(review_case_id IS NULL AND case_revision IS NULL AND actor_ref IS NULL) OR "
            "(review_case_id IS NOT NULL AND case_revision IS NOT NULL AND case_revision > 0 "
            "AND actor_ref IS NOT NULL)",
            name="ck_review_events_case_context",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id"))
    exception_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("exceptions.id"))
    review_case_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    case_revision: Mapped[int | None] = mapped_column(Integer)
    # An opaque reference supplied by the caller; it is not an authenticated identity.
    actor_ref: Mapped[str | None] = mapped_column(String(128))
    actor: Mapped[str] = mapped_column(String(128))
    action: Mapped[ReviewAction] = mapped_column(str_enum(ReviewAction))
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(64))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    rationale: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SignOff(Base):
    """One maker submission, checker approval or release, bound to a content hash.

    The row's status changes (active -> invalidated, say) but the decision itself is also
    written to review_events, which is append-only.
    """

    __tablename__ = "sign_offs"
    __table_args__ = (Index("ix_sign_offs_run_stage", "run_id", "stage", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    stage: Mapped[SignOffStage] = mapped_column(str_enum(SignOffStage))
    status: Mapped[SignOffStatus] = mapped_column(
        str_enum(SignOffStatus), default=SignOffStatus.ACTIVE
    )
    actor: Mapped[str] = mapped_column(String(128))
    rationale: Mapped[str] = mapped_column(Text)
    # SHA-256 of everything the sign-off covers (facts, metrics, policy outcomes, exceptions).
    content_hash: Mapped[str] = mapped_column(String(64))
    # The maker submission a checker approval or release refers to.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sign_offs.id", name="fk_sign_offs_parent")
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("review_events.id"))
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_reason: Mapped[str | None] = mapped_column(Text)


class ReportSection(Base):
    """Freshness of one report section, recomputed when anything feeding it changes."""

    __tablename__ = "report_sections"
    __table_args__ = (UniqueConstraint("run_id", "section_key", name="uq_report_sections_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    section_key: Mapped[str] = mapped_column(String(256))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default=FreshnessStatus.FRESH.value)
    inputs_hash: Mapped[str] = mapped_column(String(64))
    # [{"type": "field" | "metric" | "policy", "id": ..., "key": ..., "value": ...}]
    inputs: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    invalidated_reason: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class NarrativeSection(Base):
    """One revision of AI-generated analysis for one IC Note section. Never a recommendation.

    Every paragraph cites evidence-pack items and passed the code checks in app/narrative.
    Status moves draft -> accepted | rejected by a reviewer, or -> stale when a cited fact,
    calculation or the inputs it was written from change. Accept and reject decisions are also
    written to review_events, which is append-only.
    """

    __tablename__ = "narrative_sections"
    __table_args__ = (
        UniqueConstraint("run_id", "section_key", "revision", name="uq_narrative_sections_rev"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    section_key: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    # draft | accepted | rejected | stale | superseded
    status: Mapped[str] = mapped_column(String(16), default="draft")
    provider: Mapped[str] = mapped_column(String(128))
    model: Mapped[str | None] = mapped_column(String(128))
    prompt_version: Mapped[str] = mapped_column(String(32))
    inputs_hash: Mapped[str] = mapped_column(String(64))
    # [{"text": ..., "citations": ["F3", ...], "risk_flags": [...]}] (only checked paragraphs)
    paragraphs: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    # [{"text": ..., "reasons": [...]}]: what the checks refused, kept for audit
    rejected: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list)
    # {"F3": {"type": "field", "id": ..., "key": ..., "value": ..., "document": ..., "page": ...}}
    sources: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    requested_by: Mapped[str] = mapped_column(String(128))
    reviewed_by: Mapped[str | None] = mapped_column(String(128))
    review_rationale: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stale_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChangePropagation(Base):
    """What one reviewer change invalidated and recomputed. Written once, never updated."""

    __tablename__ = "change_propagations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    trigger_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("review_events.id"))
    changed_fields: Mapped[list[str]] = mapped_column(JSONType, default=list)
    # {"metrics": {"affected": [...], "changed": [...]}, "policies": {...}, "sections": {...},
    #  "sign_offs_invalidated": [...]}
    effects: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AppendOnlyViolation(RuntimeError):
    pass


@event.listens_for(ReviewEvent, "before_update")
def _forbid_review_event_update(_mapper: Mapper[Any], _conn: Any, _target: ReviewEvent) -> None:
    raise AppendOnlyViolation("review_events is append-only; record a new event instead")


@event.listens_for(ReviewEvent, "before_delete")
def _forbid_review_event_delete(_mapper: Mapper[Any], _conn: Any, _target: ReviewEvent) -> None:
    raise AppendOnlyViolation("review_events is append-only; events cannot be deleted")


@event.listens_for(ChangePropagation, "before_update")
def _forbid_propagation_update(_mapper: Mapper[Any], _conn: Any, _target: Any) -> None:
    raise AppendOnlyViolation("change_propagations is append-only")


@event.listens_for(ChangePropagation, "before_delete")
def _forbid_propagation_delete(_mapper: Mapper[Any], _conn: Any, _target: Any) -> None:
    raise AppendOnlyViolation("change_propagations is append-only")


@event.listens_for(ReviewCase, "before_update")
def _forbid_review_case_anchor_update(_mapper: Mapper[Any], _conn: Any, target: ReviewCase) -> None:
    immutable = (
        "run_id",
        "target_kind",
        "target_key",
        "generation_id",
        "generation_sha256",
        "finding_id",
        "fact_id",
        "policy_batch_id",
        "anchor_schema_version",
        "anchor_payload",
        "anchor_sha256",
    )
    state = sa_inspect(target)
    if any(state.attrs[name].history.has_changes() for name in immutable):
        raise AppendOnlyViolation("review case target and anchor are immutable")


@event.listens_for(ReviewCase, "before_delete")
def _forbid_review_case_delete(_mapper: Mapper[Any], _conn: Any, _target: ReviewCase) -> None:
    raise AppendOnlyViolation("review cases are durable and cannot be deleted")
