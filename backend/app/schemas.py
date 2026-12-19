"""API request/response contracts (Pydantic). Decimals serialise as strings."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.models import (
    Confidentiality,
    DocumentStatus,
    DocumentType,
    ExceptionKind,
    ExceptionStatus,
    ExtractionMethod,
    FieldRole,
    MetricStatus,
    OcrStatus,
    PageKind,
    PolicyOutcome,
    ReviewAction,
    ReviewCaseStatus,
    ReviewDisposition,
    RunStatus,
    Severity,
    SignOffStage,
    SignOffStatus,
    ValidationStatus,
)


def _as_utc(value: datetime) -> datetime:
    # SQLite drops tzinfo; everything we store is UTC.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------------------------------- documents


class TocEntry(BaseModel):
    level: int
    title: str
    start_page: int
    end_page: int


class DocumentRead(ORMModel):
    id: uuid.UUID
    filename: str
    doc_type: DocumentType
    classification_method: str
    classification_confidence: float | None
    classification_reason: str | None
    content_type: str
    size_bytes: int
    sha256: str
    version_label: str | None
    document_date: date | None
    owner: str | None
    confidentiality: Confidentiality
    is_synthetic: bool
    page_count: int | None
    status: DocumentStatus
    status_detail: str | None
    extractor_version: str | None
    ingested_at: UtcDatetime
    extracted_at: UtcDatetime | None


class PageSummary(ORMModel):
    page_number: int
    page_label: str | None
    width: float
    height: float
    kind: PageKind
    char_count: int
    image_coverage: float
    section_path: list[str] | None
    ocr_status: OcrStatus
    ocr_engine: str | None
    redacted_regions: list[list[float]] | None


class DocumentDetail(DocumentRead):
    toc: list[TocEntry] | None
    pages: list[PageSummary]


class EvidenceRead(ORMModel):
    id: str
    document_id: uuid.UUID
    document_sha256: str
    page_number: int
    bbox: list[float]
    text: str
    method: ExtractionMethod
    confidence: float | None
    created_at: UtcDatetime


class PageDetail(PageSummary):
    document_id: uuid.UUID
    text: str
    evidence: list[EvidenceRead]


class DuplicateDocument(BaseModel):
    message: str
    document_id: uuid.UUID


# --------------------------------------------------------------------------- runs


class RunCreate(BaseModel):
    document_ids: list[uuid.UUID] = Field(min_length=1)


class RunRead(ORMModel):
    id: uuid.UUID
    status: RunStatus
    thread_id: str
    document_ids: list[str]
    manifest: dict[str, Any] | None
    error: str | None
    created_at: UtcDatetime
    updated_at: UtcDatetime
    finished_at: UtcDatetime | None


class RunSummary(RunRead):
    # Navigation hint only. The sign-off API checks the entire chain and content hash.
    review_stage: Literal["submitted", "rejected", "approved", "released", "changed"] | None = None


# --------------------------------------------------------------------------- facts (Sprint 1+)


class ExtractedFieldRead(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID
    document_id: uuid.UUID | None
    field_key: str
    role: FieldRole
    raw_value: str
    value_text: str | None
    value_decimal: Decimal | None
    original_unit: str | None
    normalized_unit: str | None
    period: str | None
    accounting_basis: str | None
    evidence_id: str | None
    method: ExtractionMethod
    confidence: float | None
    validation_status: ValidationStatus
    supersedes_id: uuid.UUID | None
    entity: str | None
    extractor: str | None
    period_start: date | None
    period_end: date | None
    period_months: int | None
    original_value: Decimal | None
    value_date: date | None
    page_number: int | None
    source_priority: int | None
    selected_candidate_id: uuid.UUID | None
    details: dict[str, Any] | None
    created_at: UtcDatetime


class MetricRead(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID
    metric_key: str
    value: Decimal | None
    unit: str | None
    formula: str
    inputs: list[dict[str, Any]]
    status: MetricStatus
    blocked_reason: str | None
    engine_version: str
    computed_at: UtcDatetime
    exact_value: str | None = None
    formula_id: str | None = None
    formula_version: str | None = None
    calculation_status: str | None = None
    freshness_status: str | None = None
    snapshot_hash: str | None = None
    revision: int | None = None
    result_payload: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    validation_issues: list[dict[str, Any]] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)
    lineage: list[dict[str, Any]] = Field(default_factory=list)


class PolicyTestRead(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID
    rule_id: str
    rule_version: str
    clause: str
    operator: str
    threshold: str
    actual_value: str | None
    outcome: PolicyOutcome
    evidence_ids: list[str]
    metric_ids: list[str]
    explanation: str
    evaluated_at: UtcDatetime
    source: str = "engine"
    actor: str | None = None
    supersedes_id: uuid.UUID | None = None
    freshness_status: str = "fresh"
    input_hash: str | None = None
    inputs: list[dict[str, Any]] | None = None


class ExceptionRead(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID
    kind: ExceptionKind
    severity: Severity
    status: ExceptionStatus
    field_key: str | None
    title: str
    detail: str
    evidence_ids: list[str]
    candidate_ids: list[str]
    details: dict[str, Any] | None
    created_at: UtcDatetime
    resolved_at: UtcDatetime | None


class ReviewEventCreate(BaseModel):
    actor: str = Field(min_length=1, max_length=128)
    action: ReviewAction
    target_type: str = Field(min_length=1, max_length=32)
    target_id: str = Field(min_length=1, max_length=64)
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    # Every human decision must say why.
    rationale: str = Field(min_length=3)


class ReviewEventRead(ReviewEventCreate, ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID | None
    exception_id: uuid.UUID | None
    review_case_id: uuid.UUID | None = None
    case_revision: int | None = None
    actor_ref: str | None = None
    created_at: UtcDatetime


class ReviewCaseRead(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID
    target_kind: str
    target_key: str
    generation_id: uuid.UUID
    generation_sha256: str
    finding_id: uuid.UUID | None
    fact_id: uuid.UUID | None
    policy_batch_id: uuid.UUID | None
    anchor_schema_version: str
    anchor_payload: str
    anchor_sha256: str
    status: ReviewCaseStatus
    disposition: ReviewDisposition
    revision: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


class ReviewCaseEventAppend(BaseModel):
    expected_revision: int = Field(ge=0)
    # Opaque caller reference only; this contract does not authenticate or authorize it.
    actor_ref: str = Field(min_length=1, max_length=128)
    action: ReviewAction
    rationale: str = Field(min_length=3)
    status: ReviewCaseStatus
    disposition: ReviewDisposition


# --------------------------------------------------------------------------- system


class HealthRead(BaseModel):
    status: str
    version: str
    database: str
    storage: str
    ocr_engine: str | None


class StatsRead(BaseModel):
    documents: int
    documents_by_status: dict[str, int]
    synthetic_documents: int
    pages: int
    scanned_pages: int
    pages_needing_ocr_review: int
    evidence: int
    runs: int


# --------------------------------------------------------------------------- facts


class FieldSpecRead(BaseModel):
    key: str
    label: str
    group: str
    kind: str
    unit: str
    description: str
    periodic: str
    mandatory: bool
    if_missing: Severity
    sources: list[list[str]]  # authority tiers, most authoritative first
    entity_scoped: bool
    multi: bool
    section: str


class FieldDetail(BaseModel):
    """A fact with the readings behind it, so a reviewer can compare sources."""

    field: ExtractedFieldRead
    selected: ExtractedFieldRead | None
    supporting: list[ExtractedFieldRead]
    competing: list[ExtractedFieldRead]
    evidence: list[EvidenceRead]


class GroupCoverage(BaseModel):
    group: str
    total: int
    found: int


class MissingField(BaseModel):
    key: str
    label: str
    severity: Severity


class CoverageRead(BaseModel):
    mandatory_total: int
    mandatory_found: int
    missing: list[MissingField]
    by_group: list[GroupCoverage]
    candidates: int
    canonical: int
    needing_review: int
    open_exceptions: dict[str, int]


# --------------------------------------------------------------------------- review


class Decision(BaseModel):
    """Who decided, and why. Every review decision needs both."""

    actor: str = Field(min_length=1, max_length=128)
    rationale: str = Field(min_length=3, max_length=4000)


class SignOffDecision(Decision):
    # Offline fixture builders predate the interactive client. Live sessions require this.
    expected_version: str | None = Field(default=None, min_length=64, max_length=64)


class FactDecision(Decision):
    """Confirm a fact as it stands, or correct it (a typed value or a competing reading).

    The stored fact is never edited: the decision adds a new canonical row that supersedes it.
    """

    action: ReviewAction = ReviewAction.CORRECT
    field_id: uuid.UUID | None = None  # the current fact; omit for a fact that is missing
    field_key: str | None = Field(default=None, max_length=128)
    value: str | None = Field(default=None, max_length=2000)
    unit: str | None = Field(default=None, max_length=32)  # default: the catalogue unit
    candidate_id: uuid.UUID | None = None  # adopt this competing reading instead of typing
    evidence_id: str | None = Field(default=None, max_length=40)  # the region that shows it
    period: str | None = Field(default=None, max_length=64)
    entity: str | None = Field(default=None, max_length=256)
    exception_id: uuid.UUID | None = None  # the queue item this decision resolves


class PolicyDetermination(Decision):
    outcome: PolicyOutcome


class ResumeRequest(BaseModel):
    actor: str | None = Field(default=None, max_length=128)
    note: str | None = Field(default=None, max_length=2000)


class CheckpointRead(BaseModel):
    thread_id: str
    checkpoint_id: str | None
    next: list[str]
    interrupts: list[Any]
    checkpoints: int
    review_rounds: int
    review: dict[str, Any]
    durable: bool


class GateItem(BaseModel):
    category: str
    exception_id: str | None
    kind: str
    severity: str
    field_key: str | None
    rule_id: str | None
    title: str


class QueueItem(BaseModel):
    exception: ExceptionRead
    gate: str | None  # the interrupt this item triggers; None if it can wait for sign-off
    current_field_id: uuid.UUID | None
    events: list[ReviewEventRead]


class ReviewQueueRead(BaseModel):
    run_id: uuid.UUID
    run_status: RunStatus
    gates: list[GateItem]
    counts: dict[str, dict[str, int]]  # by status, by severity (open only), by gate
    items: list[QueueItem]


class FactHistory(BaseModel):
    """A fact's correction chain, oldest first: the original extraction is always kept."""

    chain: list[ExtractedFieldRead]
    events: list[ReviewEventRead]


class ComparisonRead(BaseModel):
    """Everything a reviewer needs to compare for one exception."""

    exception: ExceptionRead
    current: list[ExtractedFieldRead]  # the facts the run relies on now for this key
    history: list[ExtractedFieldRead]  # every canonical row for the key, superseded included
    candidates: list[ExtractedFieldRead]  # every reading of the key, agreeing and competing
    evidence: list[EvidenceRead]
    events: list[ReviewEventRead]
    policy_test: PolicyTestRead | None = None


class ChangePropagationRead(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID
    trigger_event_id: uuid.UUID | None
    changed_fields: list[str]
    effects: dict[str, Any]
    created_at: UtcDatetime


class DecisionResult(BaseModel):
    event: ReviewEventRead
    field: ExtractedFieldRead | None = None
    original: ExtractedFieldRead | None = None
    verification: dict[str, Any] | None = None
    exception: ExceptionRead | None = None
    policy_test: PolicyTestRead | None = None
    propagation: ChangePropagationRead | None = None


class ReportSectionRead(ORMModel):
    section_key: str
    revision: int
    status: str
    inputs_hash: str
    inputs: list[dict[str, Any]]
    invalidated_reason: str | None
    updated_at: UtcDatetime


class SignOffRead(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID
    stage: SignOffStage
    status: SignOffStatus
    actor: str
    rationale: str
    content_hash: str
    parent_id: uuid.UUID | None
    event_id: uuid.UUID | None
    summary: dict[str, Any] | None
    created_at: UtcDatetime
    closed_at: UtcDatetime | None
    closed_reason: str | None


class SignOffStatusRead(BaseModel):
    decision_version: str
    run_id: uuid.UUID
    content_hash: str
    maker: SignOffRead | None
    checker: SignOffRead | None
    release: SignOffRead | None
    history: list[SignOffRead]
    submit_blockers: list[str]
    release_blockers: list[str]
    can_submit: bool
    can_release: bool
    approval_valid: bool
    authorized_approvers_configured: bool
    policies: list[dict[str, Any]]
    pending_policies: list[str]
    failed_policies: list[str]


class LineageRead(BaseModel):
    run_id: uuid.UUID
    focus: str | None
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
