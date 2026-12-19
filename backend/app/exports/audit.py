"""Package a single draft snapshot, hashing the exact bytes delivered to the reviewer."""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Mapping
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from app.audit_chain import verify_records
from app.exports.data import TEMPLATE_VERSION, ExportData
from app.exports.ic_note import build_ic_note
from app.exports.workbook import build_review_report, build_workbook
from app.models import ExtractedField, ExtractionMethod
from app.schemas import (
    DocumentRead,
    ExceptionRead,
    ExtractedFieldRead,
    MetricRead,
    PolicyTestRead,
    ReviewEventRead,
    RunRead,
)


def _json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False).encode()


def _audit_field(row: ExtractedField) -> dict[str, Any]:
    field = ExtractedFieldRead.model_validate(row).model_dump(mode="json", exclude={"details"})
    # The compatibility columns can be rounded or empty. Audit the same strings that fed
    # calculations and the correction log, retaining older records when exact text is absent.
    if row.value_decimal_exact is not None:
        field["value_decimal"] = row.value_decimal_exact
    if row.original_value_exact is not None:
        field["original_value"] = row.original_value_exact
    return field


def build_audit(data: ExportData, release: Mapping[str, Any] | None = None) -> bytes:
    # Public read schemas keep internal keys and source files out of the package.
    run = RunRead.model_validate(data.run).model_dump(mode="json")
    workflow = run["manifest"] or {}
    extraction = workflow.get("extraction") or {}
    versions: dict[str, set[str]] = {}
    for test in data.policy_tests:
        versions.setdefault(test.rule_id, set()).add(test.rule_version)
    lineage = {
        "run_id": run["id"],
        "fields": [_audit_field(f) for f in data.fields],
        "exceptions": [
            ExceptionRead.model_validate(e).model_dump(mode="json") for e in data.exceptions
        ],
        "metrics": [MetricRead.model_validate(m).model_dump(mode="json") for m in data.metrics],
        "policy_tests": [
            PolicyTestRead.model_validate(t).model_dump(mode="json") for t in data.policy_tests
        ],
    }
    if data.narratives:
        # Only the paragraphs actually exported, never rejected provider text.
        lineage["narratives"] = [
            {
                "id": str(row.id),
                "section": row.section_key,
                "revision": row.revision,
                "status": row.status,
                "provider": row.provider,
                "model": row.model,
                "prompt_version": row.prompt_version,
                "inputs_hash": row.inputs_hash,
                "paragraphs": row.paragraphs,
                "sources": row.sources,
            }
            for row in data.narratives
        ]
    events = [ReviewEventRead.model_validate(e).model_dump(mode="json") for e in data.events]
    outputs = {
        "ipo-working.xlsx": build_workbook(data),
        "ic-note.docx": build_ic_note(data),
        "exceptions-compliance.xlsx": build_review_report(data),
        "lineage.json": _json(lineage),
        "review-events.json": _json(events),
    }
    if release is not None:
        outputs["release.json"] = _json(dict(release))
    manifest = {
        "format": "auris.audit/1",
        "run_id": run["id"],
        "run_status": run["status"],
        "created_at": run["created_at"],
        "finished_at": run["finished_at"],
        "generated_at": data.generated_at.isoformat(),
        # A released package records its maker-checker sign-off in release.json. The report
        # layouts themselves remain drafts until compared with the approved templates.
        "draft": release is None,
        "released": release is not None,
        "synthetic": data.synthetic,
        "labels": data.labels,
        "versions": {
            "template": TEMPLATE_VERSION,
            "workflow": workflow.get("workflow_version"),
            "ingestion": workflow.get("ingest_version"),
            "ocr": workflow.get("ocr_engine"),
            "vision": sorted(
                {
                    f.extractor
                    for f in data.fields
                    if f.method == ExtractionMethod.VISION_LLM and f.extractor
                }
            ),
            "extraction": extraction.get("extraction_version"),
            "extractors": extraction.get("extractors"),
            "worker_schema": extraction.get("worker_contract"),
            "math": sorted({m.engine_version for m in data.metrics}),
            "policy": {key: sorted(values) for key, values in versions.items()},
        },
        "documents": [
            DocumentRead.model_validate(d).model_dump(
                mode="json", exclude={"status_detail", "owner"}
            )
            for d in data.documents
        ],
        "review_event_ids": [event["id"] for event in events],
        # The head hash anchors the chain: keep a released package, and a later edit, deletion
        # or truncation of the recorded events shows up against it.
        "audit_chain": verify_records(events).as_dict(),
        "outputs": {
            name: {"sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content)}
            for name, content in outputs.items()
        },
    }
    stream = io.BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", _json(manifest))
        for name, content in outputs.items():
            archive.writestr(name, content)
    return stream.getvalue()
