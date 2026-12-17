"""Unit tests for isolated snapshot schemas; no authority or storage is simulated."""

import hashlib
import json
import struct
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, localcontext
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.extraction.pages import EvidenceRef
from app.extraction.periods import Period
from app.extraction.reconcile import reconcile
from app.extraction.service import _field_row
from app.extraction.types import Candidate
from app.extraction.units import Unit
from app.models import (
    Confidentiality,
    Document,
    DocumentPage,
    DocumentStatus,
    DocumentType,
    Evidence,
    EvidenceOrigin,
    ExceptionKind,
    ExceptionStatus,
    ExtractionMethod,
    FieldRole,
    OcrStatus,
    PageKind,
    ReviewException,
    Run,
    Severity,
)
from app.policy.canonical import (
    canonical_json,
    decimal_text,
    seal_digest,
    strict_json_loads,
    timestamp_text,
)
from app.policy.snapshot_capture import (
    CaptureContext,
    PersistedExtraction,
    capture_generation,
    decode_diagnostics,
)
from app.policy.snapshot_contracts import (
    ExtractionGenerationManifest,
    FCEBatchManifest,
    IngestionVerification,
    PCEInputResolution,
    SourcePin,
    load_sealed,
    source_pins_digest,
)
from app.policy.snapshot_resolver import FactRequest, ResolutionRequest, resolve_inputs


def _id(value: int) -> str:
    return str(uuid.UUID(int=value))


def _pins_hash(data: dict[str, Any]) -> str:
    return source_pins_digest(
        tuple(SourcePin.model_validate_json(json.dumps(pin)) for pin in data["sources"])
    )


@pytest.fixture
def capture() -> dict[str, Any]:
    sources = [
        {
            "document_id": _id(number),
            "document_type": "rhp",
            "sha256": str(number) * 64,
            "byte_length": number,
            "storage_namespace": "test-namespace",
            "object_key": f"test-doc-{number}",
            "object_version": "test-version",
        }
        for number in (1, 2)
    ]
    evidence = [
        {
            "evidence_id": f"e-{number}",
            "document_id": _id(number),
            "document_sha256": str(number) * 64,
            "page_number": 1,
            "location": {
                "system": "pdf_display_points",
                "width_bits": "4083200000000000",
                "height_bits": "4088c00000000000",
                "bbox_bits": [
                    "0000000000000000",
                    "0000000000000000",
                    "4024000000000000",
                    "4034000000000000",
                ],
            },
            "text": "10.0500",
            "method": "native_text",
            "origin": "extraction",
        }
        for number in (1, 2)
    ]
    candidates = [
        {
            "fact_id": _id(number + 10),
            "document_id": _id(number),
            "evidence_id": f"e-{number}",
            "page_number": 1,
            "field_key": "example.amount",
            "role": "candidate",
            "validation_status": "valid",
            "raw_value": "10.0500",
            "exact_value": "10.0500",
            "unit": "INR_crore",
            "details_json": '{"b": 2, "a": 1}',
        }
        for number in (1, 2)
    ]
    fact = {
        **candidates[0],
        "role": "canonical",
        "fact_id": _id(13),
        "selected_candidate_id": _id(11),
        "supporting_ids": [_id(12)],
    }
    data = {
        "schema_version": "auris.extraction-generation/1",
        "run_id": _id(20),
        "generation_id": _id(21),
        "attempt_no": 1,
        "workflow_version": "test-workflow",
        "verification_version": "test-verifier",
        "sealed_at": "2026-01-01T00:00:00Z",
        "request_sha256": "a" * 64,
        "sources": sources,
        "ingestion": [
            {
                "document_id": pin["document_id"],
                "observed_sha256": pin["sha256"],
                "observed_byte_length": pin["byte_length"],
                "storage_namespace": pin["storage_namespace"],
                "object_key": pin["object_key"],
                "observed_object_version": pin["object_version"],
                "extractor_version": "test-extractor",
                "verified_at": "2025-12-31T23:00:00Z",
            }
            for pin in sources
        ],
        "evidence": evidence,
        "candidates": candidates,
        "canonical_facts": [fact],
        "findings": [
            {
                "finding_id": _id(14),
                "kind": "source_conflict",
                "severity": "conditional",
                "status": "open",
                "title": "Captured finding",
                "detail": "Frozen diagnostic",
                "candidate_ids": [_id(12), _id(11)],
                "evidence_ids": ["e-2", "e-1"],
            }
        ],
    }
    data["source_pins_sha256"] = _pins_hash(data)
    return data


def _generation(data: dict[str, Any]) -> ExtractionGenerationManifest:
    return ExtractionGenerationManifest.model_validate_json(json.dumps(data))


@pytest.fixture
def batch(capture: dict[str, Any]) -> dict[str, Any]:
    observed = {
        "state": "resolved",
        "generation_id": capture["generation_id"],
        "role": "input-a",
        "fact_id": _id(13),
        "evidence_ids": ["e-1"],
        "exact_value": "10.05",
        "unit": "INR_crore",
    }
    first = {
        "run_id": capture["run_id"],
        "metric_key": "example.a",
        "revision": 2,
        "snapshot_hash": "a" * 64,
        "metric_content_sha256": "b" * 64,
        "inputs": [observed, {**observed, "role": "input-b"}],
    }
    return {
        "schema_version": "auris.fce-batch/1",
        "batch_id": _id(22),
        "run_id": capture["run_id"],
        "generation_id": capture["generation_id"],
        "generation_seal_sha256": _generation(capture).digest(),
        "request_sha256": "c" * 64,
        "bindings": [first, {**first, "metric_key": "example.b"}],
        "sealed_at": "2026-01-01T00:01:00Z",
    }


def _batch(data: dict[str, Any]) -> FCEBatchManifest:
    return FCEBatchManifest.model_validate_json(json.dumps(data))


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("-0E+999999", "0"),
        ("1E-8", "0.00000001"),
        ("-1.2300", "-1.23"),
        ("12000.00", "12000"),
        ("0.0001000", "0.0001"),
        ("1.20E+4", "12000"),
        ("876543210.12345678901234567890123456789", "876543210.12345678901234567890123456789"),
    ],
)
def test_decimal_encoding_is_exact_under_reduced_context(token: str, expected: str) -> None:
    with localcontext() as context:
        context.prec = 2
        assert decimal_text(Decimal(token)) == expected


@pytest.mark.parametrize("token", ["NaN", "sNaN", "Infinity", "-Infinity", "1E+10000", "1E-10000"])
def test_nonfinite_and_unbounded_decimals_fail_closed(token: str) -> None:
    with pytest.raises(ValueError):
        decimal_text(Decimal(token))


@pytest.mark.parametrize(
    "source",
    [
        '{"nested": {"x": 1, "\\u0078": 2}}',
        '{"x": 1.5}',
        '{"x": 1e2}',
        '{"x": NaN}',
        '{"x": Infinity}',
        '{"x": -Infinity}',
        '{"x": "\\ud800"}',
        '{"x":',
    ],
)
def test_strict_parser_rejects_ambiguous_or_malformed_json(source: str) -> None:
    with pytest.raises(ValueError):
        strict_json_loads(source)


def test_canonical_encoding_and_domain_separation() -> None:
    dt = datetime(2026, 1, 1, 5, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    record = {"z": (_id(1), None, Decimal("-0")), "d": date(2026, 1, 1), "t": dt}
    assert timestamp_text(dt) == "2026-01-01T00:00:00.000000Z"
    expected = (
        f'{{"d":"2026-01-01","t":"2026-01-01T00:00:00.000000Z","z":["{_id(1)}",null,"0"]}}'
    ).encode()
    assert canonical_json(record) == expected
    domain = "auris.test-seal.v1"
    assert (
        seal_digest(domain, record)
        == hashlib.sha256(domain.encode() + b"\0" + expected).hexdigest()
    )
    assert seal_digest(domain, record) != seal_digest("auris.test-seal.v2", record)
    assert canonical_json(uuid.UUID(int=1)) == canonical_json(_id(1))
    assert strict_json_loads('{"x":0,"y":null}') == {"x": 0, "y": None}
    for invalid in (1.5, {1: "value"}, {"unordered"}, datetime(2026, 1, 1)):
        with pytest.raises(ValueError):
            canonical_json(invalid)
    with pytest.raises(ValueError, match="invalid seal domain"):
        seal_digest("unversioned", record)
    with pytest.raises(ValueError, match="UTC offset"):
        timestamp_text(datetime(2026, 1, 1))
    assert timestamp_text(dt.astimezone(UTC)) == timestamp_text(dt)


def test_generation_seal_sorts_sets_and_round_trips(capture: dict[str, Any]) -> None:
    manifest = _generation(capture)
    for key in ("sources", "ingestion", "evidence", "candidates"):
        capture[key].reverse()
    capture["findings"][0]["candidate_ids"].reverse()
    capture["canonical_facts"][0]["exact_value"] = "10.05"
    capture["canonical_facts"][0]["details_json"] = '{ "a":1,"b":2 }'
    assert _generation(capture).digest() == manifest.digest()
    encoded = manifest.canonical_bytes().decode()
    assert load_sealed(encoded, ExtractionGenerationManifest, manifest.digest()) == manifest
    capture["findings"][0]["detail"] = "changed"
    with pytest.raises(ValueError, match="digest mismatch"):
        load_sealed(json.dumps(capture), ExtractionGenerationManifest, manifest.digest())
    with pytest.raises(ValueError, match="expected digest"):
        load_sealed(encoded, ExtractionGenerationManifest, "wrong")


@pytest.mark.parametrize(
    ("section", "field", "value", "message"),
    [
        ("ingestion", "observed_sha256", "f" * 64, "match every pinned source"),
        ("ingestion", "observed_object_version", "wrong", "match every pinned source"),
        ("ingestion", "observed_byte_length", 3, "match every pinned source"),
        ("ingestion", "verified_at", "2026-01-01T00:00:01Z", "match every pinned source"),
        ("ingestion", "verified_at", "2026-01-01T00:00:00", "UTC offset"),
        ("ingestion", "verified_at", "2026-01-01T00:00:00+00:60", "UTC offset"),
        ("sources", "byte_length", 0, "greater than 0"),
        ("sources", "object_version", " ", "pattern"),
        ("evidence", "document_sha256", "f" * 64, "pinned source and hash"),
        ("evidence", "confidence_bits", "7ff0000000000000", "must be finite"),
        ("canonical_facts", "selected_candidate_id", _id(99), "matching selected candidate"),
        ("canonical_facts", "exact_value", "NaN", "decimal string"),
        ("canonical_facts", "exact_value", "11", "matching selected candidate"),
        ("findings", "candidate_ids", [_id(99)], "uncaptured candidate"),
        ("findings", "details_json", '{"x": {}, "x": []}', "duplicate JSON key"),
    ],
)
def test_generation_rejects_invalid_nested_records(
    capture: dict[str, Any], section: str, field: str, value: object, message: str
) -> None:
    capture[section][0][field] = value
    with pytest.raises(ValidationError, match=message):
        _generation(capture)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", "auris.extraction-generation/2"),
        ("as_of", "2026-02-30"),
        ("source_pins_sha256", "f" * 64),
        ("unknown_field", True),
    ],
)
def test_generation_rejects_invalid_top_level_records(
    capture: dict[str, Any], field: str, value: object
) -> None:
    capture[field] = value
    with pytest.raises(ValidationError):
        _generation(capture)


def test_batch_sorts_metrics_but_preserves_input_sequence(
    batch: dict[str, Any], capture: dict[str, Any]
) -> None:
    manifest = _batch(batch)
    manifest.verify_generation(_generation(capture))
    assert (
        load_sealed(manifest.canonical_bytes().decode(), FCEBatchManifest, manifest.digest())
        == manifest
    )
    batch["bindings"].reverse()
    assert _batch(batch).digest() == manifest.digest()
    batch["bindings"][0]["inputs"].reverse()
    assert _batch(batch).digest() != manifest.digest()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("run_id", _id(99), "another run"),
        ("revision", 0, "greater than 0"),
        ("snapshot_hash", "not-a-hash", "pattern"),
        ("metric_content_sha256", "not-a-hash", "pattern"),
        ("inputs", [], "at least 1 item"),
    ],
)
def test_batch_rejects_malformed_metric_bindings(
    batch: dict[str, Any], field: str, value: object, message: str
) -> None:
    batch["bindings"][0][field] = value
    with pytest.raises(ValidationError, match=message):
        _batch(batch)


def test_batch_rejects_cross_generation_and_duplicate_keys(batch: dict[str, Any]) -> None:
    batch["bindings"][0]["inputs"][0]["generation_id"] = _id(99)
    with pytest.raises(ValidationError, match="belong to one generation"):
        _batch(batch)
    batch["bindings"][0]["inputs"][1]["generation_id"] = _id(99)
    with pytest.raises(ValidationError, match="another generation"):
        _batch(batch)
    batch["bindings"][0]["metric_key"] = batch["bindings"][1]["metric_key"]
    with pytest.raises(ValidationError, match="duplicate identity"):
        _batch(batch)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("fact_id", _id(99), "does not match a canonical"),
        ("evidence_ids", ["e-2"], "evidence does not match"),
        ("exact_value", "11", "does not match a canonical"),
    ],
)
def test_batch_checks_actual_captured_facts(
    batch: dict[str, Any], capture: dict[str, Any], field: str, value: object, message: str
) -> None:
    batch["bindings"][0]["inputs"][0][field] = value
    with pytest.raises(ValueError, match=message):
        _batch(batch).verify_generation(_generation(capture))


@pytest.mark.parametrize("system", ["pdf_display_points", "pptx_slide_points", "unavailable"])
def test_generation_captures_supported_evidence_locations(
    capture: dict[str, Any], system: str
) -> None:
    location = capture["evidence"][0]["location"]
    if system == "unavailable":
        location = {
            "system": system,
            "reason": "page_dimensions_unavailable",
            "recorded_bbox_bits": None,
        }
        capture["evidence"][0]["location"] = location
    else:
        location["system"] = system
        if system == "pptx_slide_points":
            capture["documents"] = [
                {
                    "document_id": capture["sources"][0]["document_id"],
                    "content_type": (
                        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
                    ),
                }
            ]
    manifest = _generation(capture)
    assert manifest.evidence[0].location.model_dump(mode="json") == location
    assert (
        load_sealed(
            manifest.canonical_bytes().decode(), ExtractionGenerationManifest, manifest.digest()
        )
        == manifest
    )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"system": "rendered_pixels"}, "union_tag_invalid"),
        ({"width_bits": "8000000000000000"}, "dimensions must be positive"),
        ({"height_bits": "7ff0000000000000"}, "must be finite"),
        ({"width_bits": None}, "valid string"),
        ({"bbox_bits": ["0000000000000000"] * 2 + ["bff0000000000000"] * 2}, "corners"),
        ({"system": "unavailable", "reason": "space_unverified"}, "extra_forbidden"),
    ],
)
def test_generation_rejects_malformed_evidence_locations(
    capture: dict[str, Any], change: dict[str, Any], message: str
) -> None:
    capture["evidence"][0]["location"].update(change)
    with pytest.raises(ValidationError, match=message):
        _generation(capture)


def test_generation_retains_capture_metadata_without_claiming_proof(
    capture: dict[str, Any],
) -> None:
    capture["documents"] = [
        {
            "document_id": capture["sources"][0]["document_id"],
            "filename": "RHP.pdf",
            "content_type": "application/pdf",
        }
    ]
    del capture["sources"][0]["object_version"]
    del capture["ingestion"][0]["observed_object_version"]
    capture["source_pins_sha256"] = _pins_hash(capture)
    for record in (capture["candidates"][0], capture["canonical_facts"][0]):
        record.update(document_id=None, evidence_id=None, details_json=None)
    capture["findings"][0]["created_at"] = "2025-12-31T23:59:00Z"
    manifest = _generation(capture)
    assert manifest.documents[0].filename == "RHP.pdf"
    assert manifest.sources[0].object_version is None
    assert manifest.ingestion[0].observed_object_version is None
    assert manifest.canonical_facts[0].evidence_id is None
    assert manifest.findings[0].created_at is not None
    assert manifest.findings[0].resolved_at is None
    assert manifest.source_retention_at_capture == "unproven"
    assert manifest.human_review_at_capture == "unproven"
    assert manifest.completeness_at_capture == "unproven"
    capture["documents"][0]["filename"] = "updated-label.pdf"
    updated = _generation(capture)
    assert updated.source_pins_sha256 == manifest.source_pins_sha256
    assert updated.digest() != manifest.digest()

    capture["documents"][0]["document_id"] = _id(99)
    with pytest.raises(ValidationError, match="metadata must reference a pinned source"):
        _generation(capture)
    capture["documents"][0]["document_id"] = capture["sources"][0]["document_id"]

    capture["human_review_at_capture"] = "approved"
    with pytest.raises(ValidationError, match="unproven"):
        _generation(capture)


def test_promotion_keeps_source_reading_but_allows_reconciliation_metadata(
    capture: dict[str, Any],
) -> None:
    fact = capture["canonical_facts"][0]
    candidate, competing = capture["candidates"]
    financial_reading = {
        "field_key": "fin.revenue_from_operations",
        "period": {"label": "FY2025", "kind": "FY", "end": "2025-03-31", "months": 12},
        "accounting_basis": "standalone",
        "method": "native_text",
        "page_number": 1,
        "extractor": "rhp-financials",
    }
    for record in (fact, candidate, competing):
        record.update(financial_reading)
    candidate.update(created_at="2025-12-31T23:51:00Z", source_priority=1)
    competing["period"] = {**competing["period"], "start": "2024-04-01"}
    fact.update(
        created_at="2025-12-31T23:52:00Z",
        source_priority=1,
        validation_status="needs_review",
        details_json='{"note":"conflicting period metadata","source_tier":1}',
        supporting_ids=[],
        competing_ids=[competing["fact_id"]],
    )
    manifest = _generation(capture)
    promoted = manifest.canonical_facts[0]
    assert promoted.validation_status.value == "needs_review"
    assert promoted.created_at != manifest.candidates[0].created_at
    assert promoted.details_json != manifest.candidates[0].details_json
    assert promoted.reading() == manifest.candidates[0].reading()

    fact["period"] = competing["period"]
    with pytest.raises(ValidationError, match="matching selected candidate"):
        _generation(capture)


def _unresolved(batch: dict[str, Any], state: str = "missing") -> dict[str, Any]:
    return {
        "state": state,
        "generation_id": batch["generation_id"],
        "role": "input-b",
        "detail": "No usable reading could be selected",
    }


@pytest.mark.parametrize("state", ["missing", "ambiguous", "blocked", "unsupported"])
def test_metric_binding_retains_unresolved_state_and_position(
    batch: dict[str, Any], capture: dict[str, Any], state: str
) -> None:
    inputs = batch["bindings"][0]["inputs"]
    inputs[1] = _unresolved(batch, state)
    if state == "ambiguous":
        inputs[1].update(
            field_key="example.amount",
            fact_ids=[_id(13)],
            candidate_ids=[_id(12), _id(11)],
            evidence_ids=["e-2", "e-1"],
        )
    manifest = _batch(batch)
    manifest.verify_generation(_generation(capture))
    assert [item.state for item in manifest.bindings[0].inputs] == ["resolved", state]
    encoded = manifest.canonical_bytes().decode()
    evidence_ids = ["e-1", "e-2"] if state == "ambiguous" else []
    assert json.loads(encoded)["bindings"][0]["inputs"][1]["evidence_ids"] == evidence_ids
    assert load_sealed(encoded, FCEBatchManifest, manifest.digest()) == manifest
    inputs.reverse()
    assert _batch(batch).digest() != manifest.digest()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"fact_ids": [_id(11)]}, "uncaptured fact"),
        ({"candidate_ids": [_id(13)]}, "uncaptured fact"),
        ({"evidence_ids": ["not-captured"]}, "uncaptured fact"),
        ({"field_key": "wrong.field", "fact_ids": [_id(13)]}, "another field"),
    ],
)
def test_metric_binding_checks_unresolved_references(
    batch: dict[str, Any], capture: dict[str, Any], change: dict[str, Any], message: str
) -> None:
    batch["bindings"][0]["inputs"] = [{**_unresolved(batch), **change}]
    with pytest.raises(ValueError, match=message):
        _batch(batch).verify_generation(_generation(capture))


def test_metric_binding_rejects_unknown_state_and_cross_generation(batch: dict[str, Any]) -> None:
    batch["bindings"][0]["inputs"] = [_unresolved(batch, "unknown")]
    with pytest.raises(ValidationError, match="union_tag_invalid"):
        _batch(batch)
    batch["bindings"][0]["inputs"] = [{**_unresolved(batch), "generation_id": _id(99)}]
    with pytest.raises(ValidationError, match="another generation"):
        _batch(batch)


def test_pce_resolution_cannot_claim_live_eligibility(batch: dict[str, Any]) -> None:
    request = {
        "schema_version": "auris.pce-input-resolution/1",
        "resolution_id": _id(23),
        "run_id": batch["run_id"],
        "as_of": "2026-01-01",
        "rule_id": "TEST",
        "rule_version": "test-1",
        "registry_bundle_sha256": "d" * 64,
        "sealed_at": "2026-01-01T00:02:00Z",
        "state": "blocked",
        "reasons": ["snapshot_unproven", "live_not_enabled"],
    }
    blocked = PCEInputResolution.model_validate_json(json.dumps(request))
    assert not blocked.live_eligible
    assert (
        load_sealed(blocked.canonical_bytes().decode(), PCEInputResolution, blocked.digest())
        == blocked
    )
    historical = {
        **request,
        "state": "historical_only",
        "generation": {
            "record_id": batch["generation_id"],
            "sha256": batch["generation_seal_sha256"],
        },
        "batch": {"record_id": batch["batch_id"], "sha256": _batch(batch).digest()},
        "requested_metric_keys": [binding["metric_key"] for binding in batch["bindings"]],
        "metric_bindings": batch["bindings"],
    }
    assert not PCEInputResolution.model_validate_json(json.dumps(historical)).live_eligible
    original_input = batch["bindings"][0]["inputs"][1]
    batch["bindings"][0]["inputs"][1] = _unresolved(batch)
    unresolved = {
        **historical,
        "batch": {"record_id": batch["batch_id"], "sha256": _batch(batch).digest()},
        "reasons": ["input_missing", "live_not_enabled"],
    }
    with pytest.raises(ValidationError, match="require a blocked resolution"):
        PCEInputResolution.model_validate_json(json.dumps(unresolved))
    blocked_unresolved = PCEInputResolution.model_validate_json(
        json.dumps({**unresolved, "state": "blocked"})
    )
    assert not blocked_unresolved.live_eligible
    batch["bindings"][0]["inputs"][1] = original_input
    for change in (
        {"live_eligible": True},
        {"state": "live_ready"},
        {"reasons": []},
        {"reasons": ["made_up"]},
        {"generation": None},
        {"batch": None},
        {"run_id": _id(99)},
    ):
        with pytest.raises(ValidationError):
            PCEInputResolution.model_validate_json(json.dumps({**historical, **change}))


@pytest.fixture
def persisted_capture():
    """Round-trip real ORM columns and use the extraction writer's fact projection."""
    run_id, document_id, generation_id = (uuid.UUID(int=i) for i in (81, 82, 83))
    observed = datetime(2025, 12, 31, 23, tzinfo=UTC)
    context = CaptureContext(
        run_id=run_id,
        generation_id=generation_id,
        attempt_no=1,
        workflow_version="test-workflow",
        verification_version="test-verifier",
        sealed_at=datetime(2026, 1, 1, tzinfo=UTC),
        request_sha256="a" * 64,
    )
    pin = SourcePin(
        document_id=document_id,
        document_type=DocumentType.RHP,
        sha256="b" * 64,
        byte_length=800,
        storage_namespace="test",
        object_key="source",
    )
    ingestion = IngestionVerification(
        document_id=document_id,
        observed_sha256=pin.sha256,
        observed_byte_length=pin.byte_length,
        storage_namespace=pin.storage_namespace,
        object_key=pin.object_key,
        extractor_version="test-extractor",
        verified_at=observed,
    )
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            document = Document(
                id=document_id,
                filename="source.pdf",
                doc_type=pin.document_type,
                classification_method="manual",
                classification_confidence=0.9,
                content_type="application/pdf",
                size_bytes=pin.byte_length,
                sha256=pin.sha256,
                storage_key=pin.object_key,
                confidentiality=Confidentiality.INTERNAL,
                page_count=1,
                status=DocumentStatus.EXTRACTED,
                ingested_at=observed,
            )
            page = DocumentPage(
                document_id=document_id,
                page_number=1,
                page_label="iv",
                width=612.0,
                height=792.0,
                kind=PageKind.NATIVE,
                char_count=20,
                image_coverage=0.0,
                ocr_status=OcrStatus.NOT_NEEDED,
            )
            ref = EvidenceRef(
                1, (12.5, 20.0, 110.0, 42.5), "1000000000", ExtractionMethod.VISION_LLM
            )
            evidence = Evidence(
                id="vision-region",
                document_id=document_id,
                document_sha256=pin.sha256,
                page_number=ref.page,
                bbox=list(ref.bbox),
                text=ref.text,
                method=ref.method,
                origin=EvidenceOrigin.EXTRACTION,
                created_at=observed,
            )
            reading = Candidate(
                "fin.revenue_from_operations",
                Decimal("1E+9"),
                Unit.INR,
                ref.text,
                ref,
                "vision-fallback-test",
                DocumentType.RHP,
                period=Period("FY", date(2025, 3, 31), 12),
                basis="standalone",
                details={
                    "model_confidence": 0.82,
                    "nested": [-0.0, {"$auris.capture.v1": "literal"}],
                },
            )
            promotion = reconcile([reading]).facts[0]
            candidate = _field_row(run_id, document, reading, FieldRole.CANDIDATE, evidence.id)
            canonical = _field_row(run_id, document, reading, FieldRole.CANONICAL, evidence.id)
            canonical.selected_candidate_id = candidate.id
            canonical.validation_status = promotion.status
            canonical.details = {
                **canonical.details,
                "supporting": [],
                "competing": [],
                "source_tier": promotion.tier,
                "note": promotion.note,
            }
            candidate.created_at = canonical.created_at = observed
            finding = ReviewException(
                run_id=run_id,
                kind=ExceptionKind.SOURCE_CONFLICT,
                severity=Severity.CONDITIONAL,
                status=ExceptionStatus.OPEN,
                field_key=reading.field_key,
                title="Captured test finding",
                detail="Example diagnostic",
                candidate_ids=[str(candidate.id)],
                evidence_ids=[evidence.id],
                details={"confidence": 0.82},
                created_at=observed,
            )
            session.add_all(
                (
                    Run(id=run_id, thread_id="test", document_ids=[str(document_id)]),
                    document,
                    page,
                    evidence,
                    candidate,
                    canonical,
                    finding,
                )
            )
            session.commit()
            # Attribute reads by the adapter now load records from SQLite, not test dictionaries.
            yield (
                context,
                PersistedExtraction(
                    documents=(document,),
                    pages=(page,),
                    evidence=(evidence,),
                    fields=(candidate, canonical),
                    findings=(finding,),
                ),
                pin,
                ingestion,
            )
    finally:
        engine.dispose()


def _capture_persisted(data) -> ExtractionGenerationManifest:
    context, records, pin, ingestion = data
    return capture_generation(context, records, sources=(pin,), ingestion=(ingestion,))


def test_capture_round_trips_exact_persisted_amounts_and_diagnostics(persisted_capture) -> None:
    _, records, pin, _ = persisted_capture
    assert records.fields[0].value_decimal_exact == "1E+2"
    assert records.fields[0].original_value_exact == "1E+9"
    with localcontext() as context:
        context.prec = 1
        manifest = _capture_persisted(persisted_capture)
    reading = manifest.canonical_facts[0]
    assert reading.reading() == manifest.candidates[0].reading()
    assert reading.exact_value == Decimal("100")
    assert reading.original_value == Decimal("1000000000")
    assert reading.period is not None and reading.period.kind == "FY"
    assert reading.period.start is None
    assert manifest.evidence[0].location.system == "pdf_display_points"
    assert manifest.evidence[0].page_label == "iv"
    assert manifest.sources == (pin,)
    assert manifest.sources[0].object_version is None
    assert manifest.source_retention_at_capture == "unproven"
    assert reading.details_json is not None
    assert '"3fea3d70a3d70a3d"' in reading.details_json
    decoded = decode_diagnostics(reading.details_json)
    assert decoded["model_confidence"] == 0.82
    assert decoded["nested"] == [-0.0, {"$auris.capture.v1": "literal"}]
    assert struct.pack(">d", decoded["nested"][0]).hex() == "8000000000000000"
    assert manifest.findings[0].details_json is not None
    assert decode_diagnostics(manifest.findings[0].details_json) == {"confidence": 0.82}
    with pytest.raises(ValueError, match="unsupported JSON number"):
        strict_json_loads('{"model_confidence":0.82}')
    assert (
        load_sealed(
            manifest.canonical_bytes().decode(), ExtractionGenerationManifest, manifest.digest()
        )
        == manifest
    )


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda records: setattr(records.fields[0], "page_number", 2), "page does not match"),
        (lambda records: setattr(records.fields[0], "document_id", None), "does not belong"),
        (lambda records: setattr(records.evidence[0], "bbox", [5, 5, 5, 20]), "positive area"),
        (lambda records: setattr(records.evidence[0], "bbox", [5, 5, 613, 30]), "within page"),
        (lambda records: setattr(records.documents[0], "size_bytes", 2), "source pin"),
    ],
)
def test_capture_rejects_bad_provenance_or_geometry(persisted_capture, mutate, message) -> None:
    mutate(persisted_capture[1])
    with pytest.raises(ValueError, match=message):
        _capture_persisted(persisted_capture)


def test_capture_does_not_guess_page_dimensions_or_slide_geometry(persisted_capture) -> None:
    context, records, pin, ingestion = persisted_capture
    pdf_without_page = capture_generation(
        context, replace(records, pages=()), sources=(pin,), ingestion=(ingestion,)
    )
    assert pdf_without_page.evidence[0].location.reason == "page_dimensions_unavailable"
    records.documents[
        0
    ].content_type = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    slide = _capture_persisted(persisted_capture)
    assert slide.evidence[0].location.system == "unavailable"
    assert slide.evidence[0].location.reason == "space_unverified"
    assert slide.evidence[0].location.recorded_bbox_bits is not None


@pytest.mark.parametrize(
    "status", ["needs_review", "invalid", "unvalidated", "superseded", "placeholder"]
)
def test_batch_cannot_bind_nonvalid_canonical_fact_as_resolved(capture, batch, status) -> None:
    capture["canonical_facts"][0]["validation_status"] = status
    generation = _generation(capture)
    batch["generation_seal_sha256"] = generation.digest()
    with pytest.raises(ValueError, match="requires a VALID canonical fact"):
        _batch(batch).verify_generation(generation)


def test_batch_does_not_bind_a_malformed_period(capture, batch) -> None:
    period = {"label": "FY2025", "kind": "FY", "end": "2025-03-31", "months": 3}
    for record in (capture["candidates"][0], capture["canonical_facts"][0]):
        record["period"] = period
    for binding in batch["bindings"]:
        for item in binding["inputs"]:
            item["period"] = period
    generation = _generation(capture)
    batch["generation_seal_sha256"] = generation.digest()
    with pytest.raises(ValueError, match="supported exact numeric reading"):
        _batch(batch).verify_generation(generation)


def test_unresolved_evidence_must_cite_its_reading_or_be_explicit_context(capture, batch) -> None:
    item = {
        **_unresolved(batch, "ambiguous"),
        "candidate_ids": [_id(11)],
        "evidence_ids": ["e-2"],
    }
    batch["bindings"][0]["inputs"][0] = item
    with pytest.raises(ValueError, match="does not cite a linked record"):
        _batch(batch).verify_generation(_generation(capture))
    item["contextual_evidence_ids"] = item["evidence_ids"]
    item["evidence_ids"] = ["e-1"]
    _batch(batch).verify_generation(_generation(capture))


def _resolution_request(**changes) -> ResolutionRequest:
    return ResolutionRequest(
        resolution_id=uuid.UUID(int=23),
        as_of=date(2026, 1, 1),
        rule_id="TEST",
        rule_version="test-1",
        registry_bundle_sha256="d" * 64,
        **changes,
    )


@pytest.mark.parametrize("state", ["resolved", "missing", "ambiguous", "blocked", "unsupported"])
def test_ordered_direct_resolution_remains_non_live(capture, state) -> None:
    if state == "ambiguous":
        capture["canonical_facts"].append(
            {
                **capture["candidates"][1],
                "fact_id": _id(15),
                "role": "canonical",
                "selected_candidate_id": _id(12),
            }
        )
    if state == "blocked":
        capture["canonical_facts"][0]["validation_status"] = "needs_review"
    if state == "unsupported":
        # A legacy numeric projection has no trustworthy exact text.
        for record in (capture["candidates"][0], capture["canonical_facts"][0]):
            record["exact_value"] = None
    field_key = "absent" if state == "missing" else "example.amount"
    request = _resolution_request(
        facts=(
            FactRequest(role="first", field_key=field_key),
            FactRequest(role="second", field_key="also-missing"),
        )
    )
    generation = _generation(capture)
    resolution = resolve_inputs(request, generation, sealed_at=generation.sealed_at)
    assert [item.role for item in resolution.inputs] == ["first", "second"]
    assert [item.state for item in resolution.inputs] == [state, "missing"]
    assert resolution.state == "blocked" and resolution.live_eligible is False
    assert resolution == resolve_inputs(request, generation, sealed_at=generation.sealed_at)


def test_resolution_verifies_exact_batch_bindings_and_generation(capture, batch) -> None:
    generation = _generation(capture)
    fce_batch = _batch(batch)
    request = _resolution_request(metric_keys=("example.a",))
    resolution = resolve_inputs(request, generation, batch=fce_batch, sealed_at=fce_batch.sealed_at)
    assert resolution.state == "historical_only"
    assert resolution.metric_bindings == fce_batch.bindings[:1]
    assert resolution.live_eligible is False
    metric = resolution.metric_bindings[0]
    altered = metric.model_copy(update={"inputs": metric.inputs[::-1]})
    with pytest.raises(ValueError, match="differs from sealed batch"):
        resolution.model_copy(update={"metric_bindings": (altered,)}).verify_sources(
            generation, fce_batch
        )
    batch["request_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="sealed FCE batch"):
        resolution.verify_sources(generation, _batch(batch))
    capture["findings"][0]["title"] = "Another generation preimage"
    with pytest.raises(ValueError, match="sealed extraction generation"):
        resolution.verify_sources(_generation(capture), fce_batch)
    with pytest.raises(ValueError, match="requires its sealed FCE batch"):
        resolution.verify_sources(generation)
    missing = resolve_inputs(
        _resolution_request(metric_keys=("absent",)),
        generation,
        batch=fce_batch,
        sealed_at=fce_batch.sealed_at,
    )
    assert missing.unbound_metric_keys == ("absent",)
    assert missing.state == "blocked" and not missing.live_eligible


def test_metric_selection_records_the_complete_partition_in_canonical_order(capture, batch) -> None:
    generation, fce_batch = _generation(capture), _batch(batch)
    forward = resolve_inputs(
        _resolution_request(metric_keys=("example.b", "absent", "example.a")),
        generation,
        batch=fce_batch,
        sealed_at=fce_batch.sealed_at,
    )
    reverse = resolve_inputs(
        _resolution_request(metric_keys=("example.a", "absent", "example.b")),
        generation,
        batch=fce_batch,
        sealed_at=fce_batch.sealed_at,
    )
    assert forward.requested_metric_keys == ("absent", "example.a", "example.b")
    assert forward.metric_bindings == fce_batch.bindings
    assert forward.unbound_metric_keys == ("absent",)
    assert forward.state == "blocked" and not forward.live_eligible
    assert forward.digest() == reverse.digest()
    loaded = load_sealed(forward.canonical_bytes().decode(), PCEInputResolution, forward.digest())
    loaded.verify_sources(generation, fce_batch)


@pytest.mark.parametrize(
    "change",
    ["omit", "unrequested_bound", "unrequested_unbound", "duplicate_requested", "overlap"],
)
def test_metric_selection_rejects_invalid_partitions_even_if_validation_was_bypassed(
    capture, batch, change
) -> None:
    generation, fce_batch = _generation(capture), _batch(batch)
    resolution = resolve_inputs(
        _resolution_request(metric_keys=("absent", "example.a")),
        generation,
        batch=fce_batch,
        sealed_at=fce_batch.sealed_at,
    )
    changes = {
        "omit": {"unbound_metric_keys": ()},
        "unrequested_bound": {"metric_bindings": fce_batch.bindings},
        "unrequested_unbound": {"unbound_metric_keys": ("absent", "not-requested")},
        "duplicate_requested": {"requested_metric_keys": ("absent", "example.a", "example.a")},
        "overlap": {"unbound_metric_keys": ("absent", "example.a")},
    }
    invalid = resolution.model_copy(update=changes[change])
    with pytest.raises(ValidationError):
        PCEInputResolution.model_validate_json(invalid.canonical_bytes())
    with pytest.raises(ValueError, match=r"requested metric|both bound and unbound"):
        invalid.verify_sources(generation, fce_batch)


def test_metric_in_batch_cannot_be_claimed_unbound(capture, batch) -> None:
    generation, fce_batch = _generation(capture), _batch(batch)
    valid = resolve_inputs(
        _resolution_request(metric_keys=("example.a",)),
        generation,
        batch=fce_batch,
        sealed_at=fce_batch.sealed_at,
    )
    data = valid.model_dump()
    data.update(state="blocked", metric_bindings=(), unbound_metric_keys=("example.a",))
    invalid = PCEInputResolution.model_validate(data)
    with pytest.raises(ValueError, match="requested keys absent in batch"):
        invalid.verify_sources(generation, fce_batch)


def test_requested_metrics_without_batch_are_blocked_but_not_marked_unbound(capture) -> None:
    generation = _generation(capture)
    request = _resolution_request(metric_keys=("example.b", "example.a"))
    resolution = resolve_inputs(request, generation, sealed_at=generation.sealed_at)
    assert resolution.requested_metric_keys == ("example.a", "example.b")
    assert resolution.batch is None
    assert resolution.metric_bindings == resolution.unbound_metric_keys == ()
    assert resolution.reasons == ("live_not_enabled", "metric_batch_missing")
    assert resolution.state == "blocked" and not resolution.live_eligible
    resolution.verify_sources(generation)

    false_absence = resolution.model_copy(update={"unbound_metric_keys": ("example.a",)})
    with pytest.raises(ValidationError, match="require a sealed FCE batch"):
        PCEInputResolution.model_validate_json(false_absence.canonical_bytes())
    with pytest.raises(ValueError, match="require a sealed FCE batch"):
        false_absence.verify_sources(generation)

    without_reason = resolution.model_copy(update={"reasons": resolution.reasons[:1]})
    with pytest.raises(ValueError, match="blocked missing-batch result"):
        without_reason.verify_sources(generation)

    with pytest.raises(ValueError, match="duplicate requested metric key"):
        resolve_inputs(
            _resolution_request(metric_keys=("example.a", "example.a")),
            generation,
            sealed_at=generation.sealed_at,
        )
