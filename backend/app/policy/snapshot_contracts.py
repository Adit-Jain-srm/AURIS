"""Frozen snapshot records. Validation and hashing do not establish authority or eligibility."""

import enum
import hmac
import re
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, ClassVar, Literal, TypeVar
from uuid import UUID

from pydantic import AfterValidator, BeforeValidator, Field, StringConstraints, model_validator

from app.extraction.periods import Period, PeriodKind
from app.extraction.units import Unit
from app.models import (
    Confidentiality,
    DocumentStatus,
    DocumentType,
    EvidenceOrigin,
    ExceptionKind,
    ExceptionStatus,
    ExtractionMethod,
    FieldRole,
    Severity,
    ValidationStatus,
)
from app.policy.canonical import (
    canonical_json,
    decimal_text,
    seal_digest,
    strict_json_loads,
    timestamp_text,
)
from app.policy.contracts import PolicyContract, RuleId, RuleVersion, Segment, Sha256, Stage, Text

Positive = Annotated[int, Field(gt=0)]
Binary64 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]


def _finite_bits(value: str) -> str:
    if int(value[:3], 16) & 0x7FF == 0x7FF:
        raise ValueError("binary64 coordinate or confidence must be finite")
    return value


FiniteBits = Annotated[Binary64, AfterValidator(_finite_bits)]


def _positive_bits(value: str) -> str:
    if not 0 < int(value, 16) < 1 << 63:
        raise ValueError("page dimensions must be positive")
    return value


PositiveBits = Annotated[FiniteBits, AfterValidator(_positive_bits)]


def _coordinate_order(value: str) -> int:
    # IEEE-754 finite magnitudes are ordered by their bits; both signed zeros compare equal.
    bits = int(value, 16)
    magnitude = bits & ((1 << 63) - 1)
    return -magnitude if bits >> 63 else magnitude


def _decimal(value: object) -> Decimal:
    if isinstance(value, str) and re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", value):
        value = Decimal(value)
    if not isinstance(value, Decimal):
        raise ValueError("expected Decimal or fixed-point decimal string")
    decimal_text(value)
    return value


def _date(value: object) -> date:
    if type(value) is date:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return date.fromisoformat(value)
    raise ValueError("expected ISO calendar date")


def _timestamp(value: object) -> datetime:
    if isinstance(value, str) and re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
        value,
    ):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime):
        raise ValueError("expected ISO timestamp with UTC offset")
    return datetime.fromisoformat(timestamp_text(value))


Amount = Annotated[Decimal, BeforeValidator(_decimal)]
CalendarDate = Annotated[date, BeforeValidator(_date)]
Instant = Annotated[datetime, BeforeValidator(_timestamp)]
_T = TypeVar("_T")
_K = TypeVar("_K", str, UUID)


def _ordered_set(items: tuple[_T, ...], key: Callable[[_T], _K]) -> tuple[_T, ...]:
    ids = [key(item) for item in items]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate identity in semantic set")
    return tuple(sorted(items, key=key))


def _details_object(source: str) -> str:
    value = strict_json_loads(source)
    if not isinstance(value, dict):
        raise ValueError("details_json must encode a JSON object")
    return canonical_json(value).decode("utf-8")


EvidenceIds = Annotated[tuple[Text, ...], AfterValidator(lambda items: _ordered_set(items, str))]
RecordIds = Annotated[tuple[UUID, ...], AfterValidator(lambda items: _ordered_set(items, str))]
Details = Annotated[str, AfterValidator(_details_object)]


class SourcePin(PolicyContract):
    document_id: UUID
    document_type: DocumentType
    sha256: Sha256
    byte_length: Positive
    storage_namespace: Text
    object_key: Text
    object_version: Text | None = None
    declared_version: Text | None = None
    document_date: CalendarDate | None = None


class CapturedDocumentMetadata(PolicyContract):
    """Document projection at capture time; kept separate from the admission-time source pin."""

    document_id: UUID
    filename: Text | None = None
    content_type: Text | None = None
    classification_method: Text | None = None
    classification_confidence_bits: FiniteBits | None = None
    classification_reason: str | None = None
    owner: str | None = None
    confidentiality: Confidentiality | None = None
    is_synthetic: bool | None = None
    page_count: Annotated[int, Field(ge=0)] | None = None
    status_at_capture: DocumentStatus | None = None
    status_detail: str | None = None
    extractor_version: str | None = None
    ingested_at: Instant | None = None
    extracted_at: Instant | None = None


def source_pins_digest(pins: tuple[SourcePin, ...]) -> str:
    ordered = _ordered_set(pins, lambda item: item.document_id)
    return seal_digest("auris.source-pins.v1", [pin.model_dump(mode="python") for pin in ordered])


class IngestionVerification(PolicyContract):
    """Records the bytes observed by a worker, not storage retention or human approval."""

    document_id: UUID
    observed_sha256: Sha256
    observed_byte_length: Positive
    storage_namespace: Text
    object_key: Text
    observed_object_version: Text | None = None
    extractor_version: Text
    ingestion_input_sha256: Sha256 | None = None
    verified_at: Instant

    def matches(self, pin: SourcePin) -> bool:
        return (
            self.document_id == pin.document_id
            and self.observed_sha256 == pin.sha256
            and self.observed_byte_length == pin.byte_length
            and self.storage_namespace == pin.storage_namespace
            and self.object_key == pin.object_key
            and self.observed_object_version == pin.object_version
        )


class CapturedPageRegion(PolicyContract):
    """Top-left origin, x right, y down; PDF coordinates use the displayed page."""

    system: Literal["pdf_display_points", "pptx_slide_points"]
    width_bits: PositiveBits
    height_bits: PositiveBits
    bbox_bits: tuple[FiniteBits, FiniteBits, FiniteBits, FiniteBits]

    @model_validator(mode="after")
    def check_box_order(self) -> "CapturedPageRegion":
        x0, y0, x1, y1 = map(_coordinate_order, self.bbox_bits)
        if x0 >= x1 or y0 >= y1:
            raise ValueError("evidence bbox corners must be ordered and enclose positive area")
        if (
            x0 < 0
            or y0 < 0
            or x1 > _coordinate_order(self.width_bits)
            or y1 > _coordinate_order(self.height_bits)
        ):
            raise ValueError("evidence bbox must be within page dimensions")
        return self


class UnavailableEvidenceLocation(PolicyContract):
    system: Literal["unavailable"]
    reason: Literal["geometry_unavailable", "page_dimensions_unavailable", "space_unverified"]
    recorded_bbox_bits: tuple[FiniteBits, FiniteBits, FiniteBits, FiniteBits] | None = None


EvidenceLocation = Annotated[
    CapturedPageRegion | UnavailableEvidenceLocation, Field(discriminator="system")
]


class CapturedEvidence(PolicyContract):
    evidence_id: Text
    document_id: UUID
    document_sha256: Sha256
    page_number: Positive
    page_label: str | None = None
    location: EvidenceLocation
    text: str
    method: ExtractionMethod
    origin: EvidenceOrigin
    confidence_bits: FiniteBits | None = None
    created_at: Instant | None = None


class CapturedPeriod(PolicyContract):
    """Preserves the extracted boundaries without filling in missing dates."""

    label: Text
    kind: PeriodKind | None = None
    start: CalendarDate | None = None
    end: CalendarDate | None = None
    months: Positive | None = None


class CapturedFact(PolicyContract):
    fact_id: UUID
    document_id: UUID | None = None
    evidence_id: Text | None = None
    field_key: Text
    role: FieldRole
    validation_status: ValidationStatus
    raw_value: str
    exact_value: Amount | None = None
    original_value: Amount | None = None
    value_text: str | None = None
    value_date: CalendarDate | None = None
    unit: Unit | None = None
    original_unit: Unit | None = None
    period: CapturedPeriod | None = None
    entity: str | None = None
    accounting_basis: str | None = None
    source_priority: Positive | None = None
    method: ExtractionMethod | None = None
    confidence_bits: FiniteBits | None = None
    extractor: str | None = None
    page_number: Positive | None = None
    created_at: Instant | None = None
    supersedes_id: UUID | None = None
    selected_candidate_id: UUID | None = None
    supporting_ids: RecordIds = ()
    competing_ids: RecordIds = ()
    details_json: Details | None = None

    def has_supported_numeric_reading(self) -> bool:
        if self.exact_value is None or self.unit in {None, Unit.TEXT, Unit.DATE, Unit.DATETIME}:
            return False
        period = self.period
        if period is None:
            return True
        if period.kind is None or period.end is None:
            return False
        try:
            return (
                Period(period.kind, period.end, period.months, period.start).label == period.label
            )
        except (ValueError, TypeError):
            return False

    def reading(self) -> tuple[object, ...]:
        """Compare the source reading, not row identity or reconciliation state."""
        return (
            self.document_id,
            self.evidence_id,
            self.field_key,
            self.raw_value,
            self.exact_value,
            self.original_value,
            self.value_text,
            self.value_date,
            self.unit,
            self.original_unit,
            self.period,
            self.entity,
            self.accounting_basis,
            self.method,
            self.confidence_bits,
            self.extractor,
            self.page_number,
            self.source_priority,
        )

    @model_validator(mode="after")
    def check_links(self) -> "CapturedFact":
        if self.exact_value is not None and self.unit is None:
            raise ValueError("exact numeric facts require a unit")
        if self.original_value is not None and self.original_unit is None:
            raise ValueError("original numeric facts require an original unit")
        if self.role == FieldRole.CANONICAL and self.selected_candidate_id is None:
            raise ValueError("canonical facts require a selected candidate")
        if self.role == FieldRole.CANDIDATE and (
            self.selected_candidate_id is not None or self.supporting_ids or self.competing_ids
        ):
            raise ValueError("candidate facts must not select or link other candidates")
        links = (self.selected_candidate_id, *self.supporting_ids, *self.competing_ids)
        if self.fact_id in links or len(set(links)) != len(links):
            raise ValueError("candidate links must be distinct and may not refer to self")
        return self


class CapturedFinding(PolicyContract):
    finding_id: UUID
    kind: ExceptionKind
    severity: Severity
    status: ExceptionStatus
    field_key: Text | None = None
    title: Text
    detail: Text
    candidate_ids: RecordIds = ()
    evidence_ids: EvidenceIds = ()
    details_json: Details | None = None
    created_at: Instant | None = None
    resolved_at: Instant | None = None


class SealedContract(PolicyContract):
    seal_domain: ClassVar[str]

    def canonical_bytes(self) -> bytes:
        return canonical_json(self.model_dump(mode="python"))

    def digest(self) -> str:
        return seal_digest(self.seal_domain, self.model_dump(mode="python"))


class ExtractionGenerationManifest(SealedContract):
    """A v1 capture, not proof of capture completeness, retention or human review."""

    seal_domain = "auris.extraction-generation.v1"
    schema_version: Literal["auris.extraction-generation/1"]
    run_id: UUID
    generation_id: UUID
    attempt_no: Positive
    as_of: CalendarDate | None = None
    workflow_version: Text
    verification_version: Text
    verification_context_json: Details = "{}"
    human_review_at_capture: Literal["unproven"] = "unproven"
    source_retention_at_capture: Literal["unproven"] = "unproven"
    completeness_at_capture: Literal["unproven"] = "unproven"
    sealed_at: Instant
    request_sha256: Sha256
    source_pins_sha256: Sha256
    sources: Annotated[tuple[SourcePin, ...], Field(min_length=1)]
    ingestion: tuple[IngestionVerification, ...]
    documents: tuple[CapturedDocumentMetadata, ...] = ()
    evidence: tuple[CapturedEvidence, ...] = ()
    candidates: tuple[CapturedFact, ...] = ()
    canonical_facts: tuple[CapturedFact, ...] = ()
    findings: tuple[CapturedFinding, ...] = ()

    @model_validator(mode="after")
    def check_capture(self) -> "ExtractionGenerationManifest":
        sources = _ordered_set(self.sources, lambda item: item.document_id)
        if self.source_pins_sha256 != source_pins_digest(sources):
            raise ValueError("source pin digest mismatch")
        ingestion = _ordered_set(self.ingestion, lambda item: item.document_id)
        documents = _ordered_set(self.documents, lambda item: item.document_id)
        evidence = _ordered_set(self.evidence, lambda item: item.evidence_id)
        candidates = _ordered_set(self.candidates, lambda item: item.fact_id)
        facts = _ordered_set(self.canonical_facts, lambda item: item.fact_id)
        findings = _ordered_set(self.findings, lambda item: item.finding_id)
        if len(sources) != len(ingestion) or not all(
            record.matches(pin) and record.verified_at <= self.sealed_at
            for pin, record in zip(sources, ingestion, strict=True)
        ):
            raise ValueError("ingestion must match every pinned source before sealing")

        pins = {pin.document_id: pin for pin in sources}
        if any(document.document_id not in pins for document in documents):
            raise ValueError("document metadata must reference a pinned source")
        evidence_by_id = {item.evidence_id: item for item in evidence}
        candidates_by_id = {item.fact_id: item for item in candidates}
        for citation in evidence:
            pin = pins.get(citation.document_id)
            if pin is None or pin.sha256 != citation.document_sha256:
                raise ValueError("evidence must reference a pinned source and hash")
        for item in (*candidates, *facts):
            if item.document_id is not None and item.document_id not in pins:
                raise ValueError("fact refers to an uncaptured source")
            if item.evidence_id is not None:
                cited = evidence_by_id.get(item.evidence_id)
                if cited is None or cited.document_id != item.document_id:
                    raise ValueError("fact evidence does not belong to its source")
                if cited.page_number != item.page_number:
                    raise ValueError("fact page does not match its evidence")
        if any(item.role != FieldRole.CANDIDATE for item in candidates):
            raise ValueError("candidates must have candidate role")
        for item in facts:
            if item.role != FieldRole.CANONICAL or item.fact_id in candidates_by_id:
                raise ValueError("invalid canonical fact role or duplicate fact identity")
            candidate_id = item.selected_candidate_id
            selected = candidates_by_id.get(candidate_id) if candidate_id is not None else None
            if selected is None or selected.reading() != item.reading():
                raise ValueError("canonical fact must cite its matching selected candidate")
            for candidate_id in (*item.supporting_ids, *item.competing_ids):
                other = candidates_by_id.get(candidate_id)
                if other is None or other.field_key != item.field_key:
                    raise ValueError("candidate lineage must resolve within the same field")
        for finding in findings:
            if set(finding.candidate_ids) - candidates_by_id.keys() or (
                set(finding.evidence_ids) - evidence_by_id.keys()
            ):
                raise ValueError("finding refers to uncaptured candidate or evidence")
        # Normalize semantic sets once at validation; ordered argument lists are untouched.
        for name, items in (
            ("sources", sources),
            ("ingestion", ingestion),
            ("documents", documents),
            ("evidence", evidence),
            ("candidates", candidates),
            ("canonical_facts", facts),
            ("findings", findings),
        ):
            object.__setattr__(self, name, items)
        return self

    def verify_inputs(self, inputs: tuple["MetricInput", ...]) -> None:
        """Require every reading and its evidence to match this exact generation."""
        facts = {fact.fact_id: fact for fact in self.canonical_facts}
        candidates = {candidate.fact_id: candidate for candidate in self.candidates}
        evidence_ids = {item.evidence_id for item in self.evidence}
        for item in inputs:
            if item.generation_id != self.generation_id:
                raise ValueError("input binding belongs to another generation")
            if isinstance(item, UnresolvedMetricInput):
                if (
                    set(item.fact_ids) - facts.keys()
                    or set(item.candidate_ids) - candidates.keys()
                    or (set(item.evidence_ids) | set(item.contextual_evidence_ids)) - evidence_ids
                ):
                    raise ValueError(
                        "unresolved input refers to uncaptured fact, candidate or evidence"
                    )
                linked = [facts[ref] for ref in item.fact_ids]
                linked.extend(candidates[ref] for ref in item.candidate_ids)
                if item.field_key is not None and any(
                    record.field_key != item.field_key for record in linked
                ):
                    raise ValueError("unresolved input reference belongs to another field")
                if set(item.evidence_ids) - {record.evidence_id for record in linked}:
                    raise ValueError("unresolved reading evidence does not cite a linked record")
                if set(item.evidence_ids) & set(item.contextual_evidence_ids):
                    raise ValueError("reading evidence and contextual evidence must be distinct")
                continue
            fact = facts.get(item.fact_id)
            if fact is None or (
                fact.exact_value,
                fact.unit,
                fact.period,
                fact.entity,
                fact.accounting_basis,
            ) != (item.exact_value, item.unit, item.period, item.entity, item.accounting_basis):
                raise ValueError("bound input does not match a canonical generation fact")
            if fact.validation_status != ValidationStatus.VALID:
                raise ValueError("resolved input requires a VALID canonical fact")
            if not fact.has_supported_numeric_reading():
                raise ValueError("resolved input requires a supported exact numeric reading")
            if item.evidence_ids != (fact.evidence_id,):
                raise ValueError("bound input evidence does not match the generation fact")


class GenerationLocalInputBinding(PolicyContract):
    state: Literal["resolved"] = "resolved"
    generation_id: UUID
    role: Text
    fact_id: UUID
    evidence_ids: Annotated[EvidenceIds, Field(min_length=1)]
    exact_value: Amount
    unit: Unit
    period: CapturedPeriod | None = None
    entity: str | None = None
    accounting_basis: str | None = None


class UnresolvedMetricInput(PolicyContract):
    state: Literal["missing", "ambiguous", "blocked", "unsupported"]
    generation_id: UUID
    role: Text
    field_key: Text | None = None
    detail: Text
    fact_ids: RecordIds = ()
    candidate_ids: RecordIds = ()
    evidence_ids: EvidenceIds = ()
    contextual_evidence_ids: EvidenceIds = ()


MetricInput = Annotated[
    GenerationLocalInputBinding | UnresolvedMetricInput, Field(discriminator="state")
]


class MetricRevisionBinding(PolicyContract):
    run_id: UUID
    metric_key: Text
    revision: Positive
    snapshot_hash: Sha256
    metric_content_sha256: Sha256
    inputs: Annotated[tuple[MetricInput, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def check_inputs(self) -> "MetricRevisionBinding":
        generations = {item.generation_id for item in self.inputs}
        if len(generations) > 1:
            raise ValueError("metric inputs must belong to one generation")
        return self


class FCEBatchManifest(SealedContract):
    seal_domain = "auris.fce-batch.v1"
    schema_version: Literal["auris.fce-batch/1"]
    batch_id: UUID
    run_id: UUID
    generation_id: UUID
    generation_seal_sha256: Sha256
    request_sha256: Sha256
    calculation_context_json: Details = "{}"
    bindings: Annotated[tuple[MetricRevisionBinding, ...], Field(min_length=1)]
    sealed_at: Instant

    @model_validator(mode="after")
    def check_bindings(self) -> "FCEBatchManifest":
        bindings = _ordered_set(self.bindings, lambda item: item.metric_key)
        for binding in bindings:
            if binding.run_id != self.run_id:
                raise ValueError("metric binding belongs to another run")
            if any(item.generation_id != self.generation_id for item in binding.inputs):
                raise ValueError("input binding belongs to another generation")
        object.__setattr__(self, "bindings", bindings)
        return self

    def verify_generation(self, manifest: ExtractionGenerationManifest) -> None:
        """Check references against one sealed capture, not against mutable extraction rows."""
        if (
            self.run_id != manifest.run_id
            or self.generation_id != manifest.generation_id
            or self.generation_seal_sha256 != manifest.digest()
            or self.sealed_at < manifest.sealed_at
        ):
            raise ValueError("batch does not reference this sealed extraction generation")
        manifest.verify_inputs(tuple(item for binding in self.bindings for item in binding.inputs))


class EligibilityReason(enum.StrEnum):
    LIVE_NOT_ENABLED = "live_not_enabled"
    SNAPSHOT_UNPROVEN = "snapshot_unproven"
    SOURCE_UNVERIFIED = "source_unverified"
    RETENTION_UNPROVEN = "retention_unproven"
    IDENTITY_UNPROVEN = "identity_unproven"
    APPROVAL_UNPROVEN = "approval_unproven"
    REVIEW_UNPROVEN = "review_unproven"
    INPUT_MISSING = "input_missing"
    INPUT_AMBIGUOUS = "input_ambiguous"
    INPUT_BLOCKED = "input_blocked"
    METRIC_BATCH_MISSING = "metric_batch_missing"
    METRIC_UNBOUND = "metric_unbound"
    METRIC_BLOCKED = "metric_blocked"
    METRIC_STALE = "metric_stale"
    UNSUPPORTED_INPUT = "unsupported_input"


class SealReference(PolicyContract):
    record_id: UUID
    sha256: Sha256


class PCEInputResolution(SealedContract):
    """Describes frozen direct inputs and metric lineage, never live eligibility."""

    seal_domain = "auris.pce-input-resolution.v1"
    schema_version: Literal["auris.pce-input-resolution/1"]
    resolution_id: UUID
    run_id: UUID
    as_of: CalendarDate
    segment: Segment | None = None
    stage: Stage | None = None
    rule_id: RuleId
    rule_version: RuleVersion
    registry_bundle_sha256: Sha256
    policy_document_sha256: Sha256 | None = None
    generation: SealReference | None = None
    batch: SealReference | None = None
    inputs: tuple[MetricInput, ...] = ()
    requested_metric_keys: EvidenceIds = ()
    metric_bindings: tuple[MetricRevisionBinding, ...] = ()
    unbound_metric_keys: EvidenceIds = ()
    state: Literal["blocked", "historical_only"]
    live_eligible: Literal[False] = False
    reasons: Annotated[tuple[EligibilityReason, ...], Field(min_length=1)]
    sealed_at: Instant

    @model_validator(mode="after")
    def check_resolution(self) -> "PCEInputResolution":
        reasons = _ordered_set(self.reasons, lambda reason: reason.value)
        bindings = _ordered_set(self.metric_bindings, lambda item: item.metric_key)
        if self.generation is None and (self.batch is not None or self.inputs or bindings):
            raise ValueError("resolved inputs and batches require a generation reference")
        self._check_metric_selection()
        inputs = (*self.inputs, *(item for binding in bindings for item in binding.inputs))
        if self.state == "historical_only":
            if not (self.inputs or bindings):
                raise ValueError("historical-only resolution requires captured inputs")
            if any(isinstance(item, UnresolvedMetricInput) for item in inputs):
                raise ValueError(
                    "unresolved metric inputs or direct inputs require a blocked resolution"
                )
        for binding in bindings:
            if binding.run_id != self.run_id:
                raise ValueError("metric binding belongs to another run")
        if self.generation is not None and any(
            item.generation_id != self.generation.record_id for item in inputs
        ):
            raise ValueError("resolved input belongs to another generation")
        object.__setattr__(self, "reasons", reasons)
        object.__setattr__(self, "metric_bindings", bindings)
        return self

    def _check_metric_selection(self) -> None:
        requested = set(self.requested_metric_keys)
        bound = {binding.metric_key for binding in self.metric_bindings}
        unbound = set(self.unbound_metric_keys)
        if len(requested) != len(self.requested_metric_keys):
            raise ValueError("duplicate requested metric key")
        if len(bound) != len(self.metric_bindings) or len(unbound) != len(self.unbound_metric_keys):
            raise ValueError("duplicate key in metric bindings or unbound metrics")
        if self.batch is None:
            if bound or unbound:
                raise ValueError("bound and unbound metrics require a sealed FCE batch")
            if requested and (
                self.state != "blocked"
                or EligibilityReason.METRIC_BATCH_MISSING not in self.reasons
                or EligibilityReason.METRIC_UNBOUND in self.reasons
            ):
                raise ValueError("unchecked metric requests require a blocked missing-batch result")
            return
        if not requested:
            raise ValueError("a sealed FCE batch requires requested metric keys")
        if bound & unbound:
            raise ValueError("a metric cannot be both bound and unbound")
        if bound | unbound != requested:
            raise ValueError("metric partition must cover exactly the requested metric keys")
        if unbound and self.state != "blocked":
            raise ValueError("unbound metrics require a blocked resolution")

    def verify_sources(
        self, generation: ExtractionGenerationManifest, batch: FCEBatchManifest | None = None
    ) -> None:
        """Verify direct facts and the complete requested metric partition against their seals."""
        self._check_metric_selection()
        generation_ref = SealReference(
            record_id=generation.generation_id, sha256=generation.digest()
        )
        if (
            self.run_id != generation.run_id
            or self.generation != generation_ref
            or self.sealed_at < generation.sealed_at
        ):
            raise ValueError("resolution does not reference this sealed extraction generation")
        generation.verify_inputs(self.inputs)
        if batch is None:
            if self.batch is not None:
                raise ValueError("resolution requires its sealed FCE batch")
            return
        if self.batch != SealReference(record_id=batch.batch_id, sha256=batch.digest()) or (
            self.sealed_at < batch.sealed_at
        ):
            raise ValueError("resolution does not reference this sealed FCE batch")
        batch.verify_generation(generation)
        by_key = {binding.metric_key: binding for binding in batch.bindings}
        requested = sorted(self.requested_metric_keys)
        expected_unbound = tuple(key for key in requested if key not in by_key)
        if self.unbound_metric_keys != expected_unbound:
            raise ValueError("unbound metrics differ from requested keys absent in batch")
        expected_bindings = tuple(by_key[key] for key in requested if key in by_key)
        if self.metric_bindings != expected_bindings:
            raise ValueError("resolution metric binding differs from sealed batch binding")


_Manifest = TypeVar("_Manifest", bound=SealedContract)


def load_sealed(source: str, contract: type[_Manifest], expected_digest: str) -> _Manifest:
    """Validate strict wire data, version and seal against a separately supplied digest."""
    if re.fullmatch(r"[0-9a-f]{64}", expected_digest) is None:
        raise ValueError("expected digest must be lowercase SHA-256 hex")
    value = strict_json_loads(source)
    manifest = contract.model_validate_json(canonical_json(value))
    if not hmac.compare_digest(manifest.digest(), expected_digest):
        raise ValueError("snapshot seal digest mismatch")
    return manifest
