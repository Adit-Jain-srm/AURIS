"""Read persisted extraction projections into a non-live generation manifest."""

import math
import re
import struct
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from app.extraction.periods import PeriodKind
from app.extraction.units import Unit
from app.models import Document, DocumentPage, Evidence, ExtractedField, FieldRole, ReviewException
from app.policy.canonical import canonical_json, strict_json_loads
from app.policy.snapshot_contracts import (
    CapturedDocumentMetadata,
    CapturedEvidence,
    CapturedFact,
    CapturedFinding,
    CapturedPageRegion,
    CapturedPeriod,
    EvidenceLocation,
    ExtractionGenerationManifest,
    IngestionVerification,
    SourcePin,
    UnavailableEvidenceLocation,
    source_pins_digest,
)

_DIAGNOSTIC_TAG = "$auris.capture.v1"
_PERSISTED_DECIMAL = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")


def _float_bits(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError("cannot capture a non-finite persisted float")
    return struct.pack(">d", value).hex()


def _optional_bits(value: float | None) -> str | None:
    return _float_bits(value) if value is not None else None


def _encode_diagnostic(value: object) -> object:
    if isinstance(value, float):
        return {_DIAGNOSTIC_TAG: ["binary64", _float_bits(value)]}
    if isinstance(value, list):
        return [_encode_diagnostic(item) for item in value]
    if isinstance(value, dict):
        encoded = {key: _encode_diagnostic(item) for key, item in value.items()}
        if _DIAGNOSTIC_TAG in value:
            # Escape real source objects using the reserved tag, including nested ones.
            return {_DIAGNOSTIC_TAG: ["object", encoded]}
        return encoded
    return value


def encode_diagnostics(value: dict[str, object] | None) -> str | None:
    """Encode JSON diagnostics without emitting float tokens or conflating strings and floats."""
    return canonical_json(_encode_diagnostic(value)).decode() if value is not None else None


def _decode_diagnostic(value: object, *, escaped: bool = False) -> object:
    if isinstance(value, list):
        return [_decode_diagnostic(item) for item in value]
    if not isinstance(value, dict):
        return value
    if not escaped and _DIAGNOSTIC_TAG in value:
        tag = value[_DIAGNOSTIC_TAG]
        if len(value) != 1 or not isinstance(tag, list) or len(tag) != 2:
            raise ValueError("invalid capture diagnostic tag")
        kind, payload = tag
        if (
            kind == "binary64"
            and isinstance(payload, str)
            and re.fullmatch("[0-9a-f]{16}", payload)
        ):
            decoded = struct.unpack(">d", bytes.fromhex(payload))[0]
            if math.isfinite(decoded):
                return decoded
        if kind == "object" and isinstance(payload, dict) and _DIAGNOSTIC_TAG in payload:
            return _decode_diagnostic(payload, escaped=True)
        raise ValueError("invalid capture diagnostic payload")
    return {key: _decode_diagnostic(item) for key, item in value.items()}


def decode_diagnostics(source: str) -> dict[str, object]:
    """Decode diagnostics produced by this adapter, not arbitrary Part A details."""
    decoded = _decode_diagnostic(strict_json_loads(source))
    if not isinstance(decoded, dict):
        raise ValueError("capture diagnostics must encode an object")
    return decoded


def _exact(value: str | None) -> Decimal | None:
    # The legacy Numeric projections are not a fallback for missing exact text.
    if value is None:
        return None
    if _PERSISTED_DECIMAL.fullmatch(value) is None:
        raise ValueError("invalid persisted exact Decimal text")
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("persisted exact Decimal is outside the supported range") from exc


def _orm_utc(value: datetime | None) -> datetime | None:
    # These ORM timestamps are written in UTC; SQLite can return them without tzinfo.
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _document(row: Document) -> CapturedDocumentMetadata:
    return CapturedDocumentMetadata(
        document_id=row.id,
        filename=row.filename,
        content_type=row.content_type,
        classification_method=row.classification_method,
        classification_confidence_bits=_optional_bits(row.classification_confidence),
        classification_reason=row.classification_reason,
        owner=row.owner,
        confidentiality=row.confidentiality,
        is_synthetic=row.is_synthetic,
        page_count=row.page_count,
        status_at_capture=row.status,
        status_detail=row.status_detail,
        extractor_version=row.extractor_version,
        ingested_at=_orm_utc(row.ingested_at),
        extracted_at=_orm_utc(row.extracted_at),
    )


def _region(row: Evidence, document: Document, page: DocumentPage | None) -> EvidenceLocation:
    if row.bbox is None:
        return UnavailableEvidenceLocation(system="unavailable", reason="geometry_unavailable")
    if len(row.bbox) != 4:
        raise ValueError("persisted evidence bbox must have four coordinates")
    x0, y0, x1, y1 = row.bbox
    bbox = (_float_bits(x0), _float_bits(y0), _float_bits(x1), _float_bits(y1))
    if document.content_type != "application/pdf":
        # PPTX page rows do not say if dimensions came from p:sldSz or the parser's default.
        return UnavailableEvidenceLocation(
            system="unavailable", reason="space_unverified", recorded_bbox_bits=bbox
        )
    if page is None or page.width is None or page.height is None:
        return UnavailableEvidenceLocation(
            system="unavailable", reason="page_dimensions_unavailable", recorded_bbox_bits=bbox
        )
    return CapturedPageRegion(
        system="pdf_display_points",
        width_bits=_float_bits(page.width),
        height_bits=_float_bits(page.height),
        bbox_bits=bbox,
    )


def _evidence(row: Evidence, document: Document, page: DocumentPage | None) -> CapturedEvidence:
    return CapturedEvidence(
        evidence_id=row.id,
        document_id=row.document_id,
        document_sha256=row.document_sha256,
        page_number=row.page_number,
        page_label=page.page_label if page is not None else None,
        location=_region(row, document, page),
        text=row.text,
        method=row.method,
        origin=row.origin,
        confidence_bits=_optional_bits(row.confidence),
        created_at=_orm_utc(row.created_at),
    )


def _period(row: ExtractedField) -> CapturedPeriod | None:
    if row.period is None:
        if (row.period_start, row.period_end, row.period_months) != (None, None, None):
            raise ValueError("persisted period boundaries have no period label")
        return None
    # Recognize the exact label formats emitted by Period.label, without filling any boundaries.
    kind: PeriodKind | None = None
    if re.fullmatch(r"FY[0-9]{4}", row.period):
        kind = "FY"
    elif re.fullmatch(r"[0-9]+M_to_[0-9]{4}-[0-9]{2}-[0-9]{2}", row.period):
        kind = "STUB"
    elif re.fullmatch(r"AS_AT_[0-9]{4}-[0-9]{2}-[0-9]{2}", row.period):
        kind = "AS_AT"
    return CapturedPeriod(
        label=row.period,
        kind=kind,
        start=row.period_start,
        end=row.period_end,
        months=row.period_months,
    )


def _candidate_links(details: dict[str, object] | None, key: str) -> tuple[UUID, ...]:
    values = (details or {}).get(key, [])
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ValueError(f"invalid persisted {key} candidate links")
    return tuple(UUID(value) for value in values)


def _fact(row: ExtractedField) -> CapturedFact:
    canonical = row.role == FieldRole.CANONICAL
    return CapturedFact(
        fact_id=row.id,
        document_id=row.document_id,
        evidence_id=row.evidence_id,
        field_key=row.field_key,
        role=row.role,
        validation_status=row.validation_status,
        raw_value=row.raw_value,
        exact_value=_exact(row.value_decimal_exact),
        original_value=_exact(row.original_value_exact),
        value_text=row.value_text,
        value_date=row.value_date,
        unit=Unit(row.normalized_unit) if row.normalized_unit is not None else None,
        original_unit=Unit(row.original_unit) if row.original_unit is not None else None,
        period=_period(row),
        entity=row.entity,
        accounting_basis=row.accounting_basis,
        source_priority=row.source_priority,
        method=row.method,
        confidence_bits=_optional_bits(row.confidence),
        extractor=row.extractor,
        page_number=row.page_number,
        created_at=_orm_utc(row.created_at),
        supersedes_id=row.supersedes_id,
        selected_candidate_id=row.selected_candidate_id,
        supporting_ids=_candidate_links(row.details, "supporting") if canonical else (),
        competing_ids=_candidate_links(row.details, "competing") if canonical else (),
        details_json=encode_diagnostics(row.details),
    )


def _finding(row: ReviewException) -> CapturedFinding:
    return CapturedFinding(
        finding_id=row.id,
        kind=row.kind,
        severity=row.severity,
        status=row.status,
        field_key=row.field_key,
        title=row.title,
        detail=row.detail,
        candidate_ids=tuple(UUID(value) for value in row.candidate_ids),
        evidence_ids=tuple(row.evidence_ids),
        details_json=encode_diagnostics(row.details),
        created_at=_orm_utc(row.created_at),
        resolved_at=_orm_utc(row.resolved_at),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class CaptureContext:
    run_id: UUID
    generation_id: UUID
    attempt_no: int
    workflow_version: str
    verification_version: str
    sealed_at: datetime
    request_sha256: str
    as_of: date | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class PersistedExtraction:
    documents: tuple[Document, ...]
    pages: tuple[DocumentPage, ...]
    evidence: tuple[Evidence, ...]
    fields: tuple[ExtractedField, ...]
    findings: tuple[ReviewException, ...]


def capture_generation(
    context: CaptureContext,
    records: PersistedExtraction,
    *,
    sources: tuple[SourcePin, ...],
    ingestion: tuple[IngestionVerification, ...],
) -> ExtractionGenerationManifest:
    """Map caller-selected ORM rows. This neither loads a run nor authenticates capture proofs."""
    documents = {row.id: row for row in records.documents}
    pins = {pin.document_id: pin for pin in sources}
    if len(documents) != len(records.documents) or documents.keys() != pins.keys():
        raise ValueError("persisted documents must exactly match the admission-time source IDs")
    for pin in sources:
        document = documents[pin.document_id]
        if (document.sha256, document.size_bytes, document.doc_type, document.storage_key) != (
            pin.sha256,
            pin.byte_length,
            pin.document_type,
            pin.object_key,
        ):
            raise ValueError("persisted document differs from its admission-time source pin")

    pages = {(row.document_id, row.page_number): row for row in records.pages}
    if len(pages) != len(records.pages) or any(doc_id not in documents for doc_id, _ in pages):
        raise ValueError("duplicate page or page outside the captured documents")
    if any(row.document_id not in documents for row in records.evidence):
        raise ValueError("persisted evidence refers to an uncaptured document")
    if any(row.run_id != context.run_id for row in records.fields) or any(
        finding.run_id != context.run_id for finding in records.findings
    ):
        raise ValueError("persisted field or finding belongs to another run")
    fields = tuple(_fact(row) for row in records.fields)
    return ExtractionGenerationManifest(
        schema_version="auris.extraction-generation/1",
        run_id=context.run_id,
        generation_id=context.generation_id,
        attempt_no=context.attempt_no,
        as_of=context.as_of,
        workflow_version=context.workflow_version,
        verification_version=context.verification_version,
        sealed_at=context.sealed_at,
        request_sha256=context.request_sha256,
        source_pins_sha256=source_pins_digest(sources),
        sources=sources,
        ingestion=ingestion,
        documents=tuple(_document(row) for row in records.documents),
        evidence=tuple(
            _evidence(
                row, documents[row.document_id], pages.get((row.document_id, row.page_number))
            )
            for row in records.evidence
        ),
        candidates=tuple(field for field in fields if field.role == FieldRole.CANDIDATE),
        canonical_facts=tuple(field for field in fields if field.role == FieldRole.CANONICAL),
        findings=tuple(_finding(row) for row in records.findings),
    )
