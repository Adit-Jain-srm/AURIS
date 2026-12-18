"""The evidence pack: the only thing a narrative provider is given.

It holds verified facts (validation status ``valid``: extracted and checked, or confirmed by a
reviewer) and fresh computed calculations, each with a short ID the model must cite. Facts that
need review, placeholders, the bank's own policy and exposure data, and anything from a document
more confidential than allowed are left out, and the pack says how many were left out and why.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exports.data import _catalogue_order, _display
from app.extraction.catalog import get_spec
from app.models import (
    Confidentiality,
    Document,
    ExtractedField,
    Metric,
    MetricStatus,
    Run,
    ValidationStatus,
)
from app.review.facts import active_fields
from app.review.lineage import current_metrics

CONFIDENTIALITY_ORDER = (
    Confidentiality.PUBLIC,
    Confidentiality.INTERNAL,
    Confidentiality.CONFIDENTIAL,
    Confidentiality.RESTRICTED,
)
# The bank's own policy thresholds, exposure and holdings describe the bank, not the issuer.
# They stay in the policy tables and are never sent for narrative.
_EXCLUDED_GROUPS = {"policy", "exposure", "market"}
_EXCLUDED_PREFIXES = ("holding.bank_", "snapshot.")

# Which pack items each section is mainly about (a hint for the model; any item may be cited).
SECTION_GROUPS: dict[str, tuple[str, ...]] = {
    "business": ("issuer", "governance", "issue", "capital", "lockin"),
    "financial": ("financial",),
    "valuation": ("valuation", "capital", "issue"),
    "anchor": ("anchor",),
    "risks": ("risk", "contingent", "rating"),
}


@dataclass
class EvidencePack:
    run_id: uuid.UUID
    items: list[dict[str, Any]]
    excluded: dict[str, int] = field(default_factory=dict)
    # item ID -> what a narrative row stores to tell later whether the source changed
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def by_id(self) -> dict[str, dict[str, Any]]:
        return {item["id"]: item for item in self.items}

    @property
    def inputs_hash(self) -> str:
        encoded = json.dumps(self.items, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(encoded.encode()).hexdigest()

    def public(self) -> dict[str, Any]:
        """What is sent to a provider (and shown to a reviewer): the items, nothing else."""
        return {"items": self.items, "excluded": self.excluded}


def allowed(document: Document | None, max_level: Confidentiality | None) -> bool:
    """May facts from this document go to the provider? None: nothing leaves the deployment."""
    if max_level is None:
        return True
    if document is None:
        return False
    if document.is_synthetic:
        return True
    level = CONFIDENTIALITY_ORDER.index(document.confidentiality)
    return level <= CONFIDENTIALITY_ORDER.index(max_level)


def _citation(document: Document | None, page: int | None) -> str:
    if document is None:
        return "no source"
    return f"{document.filename} p.{page}" if page else document.filename


def build_pack(
    session: Session, run_id: uuid.UUID, max_level: Confidentiality | None
) -> EvidencePack:
    """``max_level`` None: no confidentiality filter (the provider sends nothing anywhere)."""
    run = session.get(Run, run_id)
    ids = [uuid.UUID(str(d)) for d in (run.document_ids if run else None) or []]
    documents = (
        {d.id: d for d in session.scalars(select(Document).where(Document.id.in_(ids)))}
        if ids
        else {}
    )
    pack = EvidencePack(run_id=run_id, items=[])

    def skip(reason: str) -> None:
        pack.excluded[reason] = pack.excluded.get(reason, 0) + 1

    included: dict[str, str] = {}  # field id -> item id
    blocked_fields: set[str] = set()
    order = {key: i for i, key in enumerate(_catalogue_order())}
    rows = sorted(
        active_fields(session, run_id),
        key=lambda r: (order.get(r.field_key, 10_000), r.period or "", r.entity or ""),
    )
    for row in rows:
        try:
            spec = get_spec(row.field_key)
        except KeyError:
            continue
        document = documents.get(row.document_id) if row.document_id else None
        if spec.group in _EXCLUDED_GROUPS or row.field_key.startswith(_EXCLUDED_PREFIXES):
            skip("bank policy, exposure or market data (not about the issuer)")
            blocked_fields.add(str(row.id))
            continue
        if row.validation_status != ValidationStatus.VALID:
            skip(f"not verified ({row.validation_status.value})")
            blocked_fields.add(str(row.id))
            continue
        if not allowed(document, max_level):
            skip("document more confidential than allowed for an external model")
            blocked_fields.add(str(row.id))
            continue
        value, number = _display(row)
        item_id = f"F{len(included) + 1}"
        included[str(row.id)] = item_id
        pack.items.append(
            {
                "id": item_id,
                "type": "fact",
                "group": spec.group,
                "key": row.field_key,
                "label": spec.label,
                "value": value,
                "number": format(number, "f") if number is not None else None,
                "period": row.period or "",
                "entity": row.entity or "",
                "basis": row.accounting_basis or "",
                "citation": _citation(document, row.page_number),
            }
        )
        pack.sources[item_id] = _field_source(row, document)

    for metric in current_metrics(session, run_id):
        if metric.metric_key.startswith(("holding.bank", "exposure.")):
            skip("bank policy, exposure or market data (not about the issuer)")
            continue
        if metric.status != MetricStatus.COMPUTED or not (metric.exact_value or metric.value):
            continue
        inputs = [str(i.get("field_id", "")) for i in metric.inputs or []]
        if any(i in blocked_fields or (i and i not in included) for i in inputs):
            skip("calculation uses an input that is not in the pack")
            continue
        item_id = f"C{sum(1 for i in pack.items if i['type'] == 'calculation') + 1}"
        value = str(metric.exact_value or metric.value)
        pack.items.append(
            {
                "id": item_id,
                "type": "calculation",
                "group": metric.metric_key.split(".", 1)[0],
                "key": metric.metric_key,
                "label": metric.metric_key.replace("_", " ").replace(".", ": "),
                "value": f"{value} {metric.unit or ''}".rstrip(),
                "number": value,
                "formula": metric.formula_id or metric.formula,
                "inputs": [included[i] for i in inputs if i in included],
                "citation": "AURIS calculation from "
                + (", ".join(included[i] for i in inputs if i in included) or "recorded inputs"),
            }
        )
        pack.sources[item_id] = _metric_source(metric)
    return pack


def _field_source(row: ExtractedField, document: Document | None) -> dict[str, Any]:
    return {
        "type": "field",
        "id": str(row.id),
        "key": row.field_key,
        "document": document.filename if document else "",
        "page": row.page_number,
        "evidence_id": row.evidence_id or "",
    }


def _metric_source(metric: Metric) -> dict[str, Any]:
    return {
        "type": "metric",
        "id": str(metric.id),
        "key": metric.metric_key,
        "snapshot_hash": metric.snapshot_hash,
    }
