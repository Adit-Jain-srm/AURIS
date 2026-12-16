"""What an export needs from a run, read once: documents, canonical facts, open exceptions."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.extraction.catalog import FieldSpec, get_spec
from app.models import (
    Document,
    ExtractedField,
    FieldRole,
    ReviewException,
    Run,
    Severity,
)

TEMPLATE_VERSION = "templates-0.1.0 (draft; mapping not verified against an approved sample)"

# The seven policy rules from the sprint plan. Definitions still to be confirmed against the
# approved Investment Policy are flagged; see Docs/contracts/policy-rules.md. Nothing here is
# evaluated: the policy engine is not built, and an unresolved rule must never pass.
POLICY_RULES: tuple[tuple[str, str, str], ...] = (
    ("R01", "Credit rating at least BBB- with a stable outlook", "confirm the rating scale mapping across agencies"),
    ("R02", "Post-issue market capitalisation of ₹2,000 crore", "operator (> or >=) to confirm from the approved policy"),
    ("R03", "Profitable in each of the preceding three years", "definition of profit (PAT? consolidated?) to confirm"),
    ("R04", "Post-issue free float of at least 10%", "definition of free float to confirm"),
    ("R05", "Bank holding below 1%", "denominator and scope to confirm"),
    ("R06", "₹50 crore industry / group allotment concentration", "scope and entity mapping to confirm"),
    ("R07", "5% stop-loss from the acquisition price", "stage of application to confirm from the approved policy; never invent a pre-acquisition price"),
)  # fmt: skip

_SEVERITY_ORDER = {s: i for i, s in enumerate(Severity)}


@dataclass(frozen=True)
class ExportFact:
    spec: FieldSpec
    value: str  # as a person reads it, with its unit
    number: Decimal | None  # in the canonical unit, for number cells
    unit: str
    period: str
    basis: str
    entity: str
    status: str
    document: str
    page: int | None
    evidence_id: str
    tier: int | None

    @property
    def citation(self) -> str:
        if not self.document:
            return "no source"
        page = f" p.{self.page}" if self.page else ""
        evidence = f" [{self.evidence_id}]" if self.evidence_id else ""
        return f"{self.document}{page}{evidence}"


@dataclass
class ExportData:
    run: Run
    documents: list[Document]
    facts: list[ExportFact]
    exceptions: list[ReviewException]
    generated_at: datetime

    @property
    def synthetic(self) -> bool:
        return any(d.is_synthetic for d in self.documents)

    @property
    def issuer(self) -> str:
        for fact in self.facts:
            if fact.spec.key == "issuer.name":
                return fact.value
        return "(issuer not extracted)"

    def group(self, *groups: str) -> list[ExportFact]:
        return [f for f in self.facts if f.spec.group in groups]

    @property
    def labels(self) -> list[str]:
        """The banner every page / sheet carries."""
        lines = ["DRAFT: not approved. For review only; not an investment decision."]
        if self.synthetic:
            lines.append("Contains SYNTHETIC test documents: NOT Tonbo data, NOT a Tonbo result.")
        lines.append(
            "Template mapping is proposed, not verified: it has not been checked against an "
            "approved sample template."
        )
        return lines


def _plain(number: Decimal) -> str:
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _display(row: ExtractedField) -> tuple[str, Decimal | None]:
    unit = row.normalized_unit or ""
    if row.value_decimal is not None:
        number = Decimal(row.value_decimal)
        text = _plain(number)
        if unit == "INR_crore":
            return f"₹ {text} crore", number
        if unit == "INR_per_share":
            return f"₹ {text} per share", number
        if unit == "percent":
            return f"{text}%", number
        if unit in {"", "count", "text"}:
            return text, number
        return f"{text} {unit.replace('_', ' ')}", number
    if row.value_date is not None:
        return row.value_date.isoformat(), None
    return (row.value_text or row.raw_value or "").strip(), None


def load_export(session: Session, run_id: uuid.UUID) -> ExportData | None:
    run = session.get(Run, run_id)
    if run is None:
        return None
    ids = [uuid.UUID(str(d)) for d in run.document_ids or []]
    documents = list(session.scalars(select(Document).where(Document.id.in_(ids)))) if ids else []
    documents.sort(key=lambda d: (d.doc_type.value, d.filename))
    names = {d.id: d.filename for d in documents}
    rows = session.scalars(
        select(ExtractedField).where(
            ExtractedField.run_id == run_id, ExtractedField.role == FieldRole.CANONICAL
        )
    )
    facts: list[ExportFact] = []
    for row in rows:
        try:
            spec = get_spec(row.field_key)
        except KeyError:
            continue
        value, number = _display(row)
        facts.append(
            ExportFact(
                spec=spec,
                value=value,
                number=number,
                unit=row.normalized_unit or "",
                period=row.period or "",
                basis=row.accounting_basis or "",
                entity=row.entity or "",
                status=row.validation_status.value,
                document=names.get(row.document_id, "") if row.document_id else "",
                page=row.page_number,
                evidence_id=row.evidence_id or "",
                tier=row.source_priority,
            )
        )
    order = {spec_key: i for i, spec_key in enumerate(_catalogue_order())}
    facts.sort(key=lambda f: (order.get(f.spec.key, 10_000), f.period, f.entity))
    exceptions = list(
        session.scalars(select(ReviewException).where(ReviewException.run_id == run_id))
    )
    exceptions.sort(key=lambda e: (_SEVERITY_ORDER[e.severity], e.kind.value, e.title))
    return ExportData(run, documents, facts, exceptions, datetime.now(UTC))


def _catalogue_order() -> list[str]:
    from app.extraction.catalog import all_specs

    return [s.key for s in all_specs()]
