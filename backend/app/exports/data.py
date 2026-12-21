"""Run-scoped inputs shared by all draft exports. Never recalculate or approve a result."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exports.templates import TEMPLATE_VERSION  # noqa: F401  (re-exported)
from app.extraction.catalog import FieldSpec, get_spec
from app.models import (
    Document,
    Evidence,
    ExtractedField,
    FieldRole,
    Metric,
    MetricStatus,
    NarrativeSection,
    PolicyTest,
    ReviewEvent,
    ReviewException,
    Run,
    Severity,
)
from app.review.red_flags import Check, red_flags

# Presentation is tied to the stored formula revision, independent of the live engine.
CONCENTRATION = "anchor.largest_allocation_pct"
ALLOCATION = "anchor.allocation_crore"
_FORMULA_LABELS = {
    "anchor.largest_allocation_pct.v1": "Largest investor shares / total anchor shares × 100",
    "anchor.allocation_crore.v1": "Total anchor shares × allocation price / 10,000,000",
}

# The seven policy rules from the sprint plan. Definitions still to be confirmed against the
# approved Investment Policy are flagged. Only stored evaluations supply outcomes.
POLICY_RULES: tuple[tuple[str, str, str], ...] = (
    ("R01", "Minimum credit rating, with a stable outlook", "confirm the rating scale mapping across agencies"),
    ("R02", "Minimum post-issue market capitalisation", "operator (> or >=) to confirm from the approved policy"),
    ("R03", "Profitable in each of the required preceding years", "definition of profit (PAT? consolidated?) to confirm"),
    ("R04", "Minimum post-issue free float", "definition of free float to confirm"),
    ("R05", "Maximum bank holding after the issue", "denominator and scope to confirm"),
    ("R06", "Industry / group allotment concentration limit", "scope and entity mapping to confirm"),
    ("R07", "Stop-loss from the acquisition price", "stage of application to confirm from the approved policy; never invent a pre-acquisition price"),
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
    field_id: str = ""

    @property
    def citation(self) -> str:
        if not self.document:
            return "no source"
        page = f" p.{self.page}" if self.page else ""
        evidence = f" [{self.evidence_id}]" if self.evidence_id else ""
        return f"{self.document}{page}{evidence}"


@dataclass(frozen=True)
class PolicyRow:
    rule_id: str
    criterion: str
    result: PolicyTest | None

    @property
    def outcome(self) -> str:
        if self.result is None:
            return "NOT EVALUATED"
        outcome = self.result.outcome.value.upper().replace("_", " ")
        # A superseded evaluation is kept for the audit trail, never shown as current.
        if getattr(self.result, "freshness_status", "fresh") == "stale":
            return f"{outcome} (STALE)"
        return outcome


def _current_first(tests: list[PolicyTest]) -> list[PolicyTest]:
    """The outcome in force first (a fresh reviewer decision, else the latest fresh evaluation),
    then the other fresh rows, then stale ones; each group oldest first."""
    fresh = [t for t in tests if getattr(t, "freshness_status", "fresh") != "stale"]
    reviewer = [t for t in fresh if getattr(t, "source", "engine") == "reviewer"]
    current = (reviewer or fresh)[-1:] if fresh else []
    rest = [t for t in fresh if t not in current]
    stale = [t for t in tests if t not in fresh]
    return [*current, *rest, *stale]


def uses_v1_formula(metric: Metric) -> bool:
    return metric.formula_version == "1" and metric.formula_id == f"{metric.metric_key}.v1"


def metric_formula(metric: Metric) -> str:
    recorded = metric.formula_id or metric.formula
    label = _FORMULA_LABELS.get(recorded) if uses_v1_formula(metric) else None
    return f"{recorded} · {label}" if label else recorded


def metric_display(metric: Metric) -> str:
    """Never present a stale or blocked calculation as a usable value."""
    if metric.freshness_status == "stale":
        return "STALE"
    if metric.status != MetricStatus.COMPUTED:
        return metric.status.value.upper()
    value = getattr(metric, "exact_value", None) or metric.value
    return f"{value} {metric.unit or ''}".rstrip() if value is not None else "UNAVAILABLE"


@dataclass
class ExportData:
    run: Run
    documents: list[Document]
    facts: list[ExportFact]
    exceptions: list[ReviewException]
    generated_at: datetime
    fields: list[ExtractedField]
    metrics: list[Metric]
    policy_tests: list[PolicyTest]
    events: list[ReviewEvent]
    # AI-written analysis the note may show: current draft or accepted sections whose cited
    # facts and calculations are unchanged. Stale, rejected and superseded ones are left out.
    narratives: list[NarrativeSection] = field(default_factory=list)
    policy_sources: dict[str, tuple[str, int]] = field(default_factory=dict)
    red_flags: list[Check] = field(default_factory=list)

    def facts_for(self, key: str) -> list[ExportFact]:
        return [f for f in self.facts if f.spec.key == key]

    def fact(self, key: str, entity: str = "") -> ExportFact | None:
        """The fact for a key with no period (or the first one), for one entity."""
        found = [f for f in self.facts_for(key) if f.entity == entity]
        return found[0] if found else None

    def latest(self, key: str) -> ExportFact | None:
        """The most recent full-year value of a period field (else the latest period)."""
        found = [f for f in self.facts_for(key) if not f.entity]
        if not found:
            return None
        full_year = [f for f in found if f.period.startswith("FY")]
        period = max(f.period for f in (full_year or found))
        matches = [f for f in found if f.period == period]
        return matches[0] if len(matches) == 1 else None

    def metric_facts(self, key: str) -> list[ExportFact]:
        """Use the exact input revisions the engine validated, never a similar-looking period."""
        metric = self.fresh_metrics.get(key)
        if metric is None:
            return []
        valid = {f.field_id: f for f in self.facts if f.field_id and f.status == "valid"}
        ids = [str(i.get("field_id", "")) for i in metric.inputs or []]
        return [valid[i] for i in ids] if all(i in valid for i in ids) else []

    @property
    def pe_eps(self) -> ExportFact | None:
        matches = {
            f.field_id: f
            for key in ("valuation.pe_cap_diluted", "valuation.pe_floor_diluted")
            for f in self.metric_facts(key)
            if f.spec.key == "fin.eps_diluted"
        }
        return next(iter(matches.values())) if len(matches) == 1 else None

    @property
    def fresh_metrics(self) -> dict[str, Metric]:
        latest: dict[str, Metric] = {}
        for m in self.metrics:
            if m.status == MetricStatus.COMPUTED and m.freshness_status != "stale":
                latest[m.metric_key] = m
        return latest

    @property
    def policy_rows(self) -> list[PolicyRow]:
        # Keep every recorded version, including any additional exposure checks.
        rows: list[PolicyRow] = []
        for rule, criterion, unresolved in POLICY_RULES:
            results = _current_first([test for test in self.policy_tests if test.rule_id == rule])
            if results:
                rows.extend(PolicyRow(rule, test.clause, test) for test in results)
            else:
                rows.append(PolicyRow(rule, f"{criterion} ({unresolved})", None))
        mandatory = {rule for rule, _, _ in POLICY_RULES}
        rows.extend(
            PolicyRow(t.rule_id, t.clause, t)
            for t in self.policy_tests
            if t.rule_id not in mandatory
        )
        return rows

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
            "Layout follows the approved sample templates. Blank yellow cells and fields marked "
            "'analyst to complete' are for the reviewer; nothing in them comes from a source."
        )
        if self.narratives:
            lines.append(
                "Contains AI-generated analysis, labelled as such and subject to analyst review."
            )
        return lines


def _plain(number: Decimal) -> str:
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _display(row: ExtractedField) -> tuple[str, Decimal | None]:
    unit = row.normalized_unit or ""
    exact = getattr(row, "value_decimal_exact", None)
    number = Decimal(exact) if exact is not None else row.value_decimal
    if number is not None:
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
    rows = list(
        session.scalars(
            select(ExtractedField)
            .where(ExtractedField.run_id == run_id)
            .order_by(ExtractedField.field_key, ExtractedField.created_at, ExtractedField.id)
        )
    )
    replaced = {row.supersedes_id for row in rows if row.supersedes_id is not None}
    facts: list[ExportFact] = []
    for row in rows:
        # Reports show the facts the run relies on now; superseded rows stay in the lineage.
        if row.role != FieldRole.CANONICAL or row.id in replaced:
            continue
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
                field_id=str(row.id),
            )
        )
    order = {spec_key: i for i, spec_key in enumerate(_catalogue_order())}
    facts.sort(key=lambda f: (order.get(f.spec.key, 10_000), f.period, f.entity))
    exceptions = list(
        session.scalars(select(ReviewException).where(ReviewException.run_id == run_id))
    )
    exceptions.sort(key=lambda e: (_SEVERITY_ORDER[e.severity], e.kind.value, e.title, e.id))
    metrics = list(
        session.scalars(
            select(Metric)
            .where(Metric.run_id == run_id)
            .order_by(Metric.metric_key, Metric.computed_at, Metric.id)
        )
    )
    policy_tests = list(
        session.scalars(
            select(PolicyTest)
            .where(PolicyTest.run_id == run_id)
            .order_by(PolicyTest.rule_id, PolicyTest.evaluated_at, PolicyTest.id)
        )
    )
    exception_ids = select(ReviewException.id).where(ReviewException.run_id == run_id)
    events = list(
        session.scalars(
            select(ReviewEvent)
            .where(
                (ReviewEvent.run_id == run_id)
                | (ReviewEvent.run_id.is_(None) & ReviewEvent.exception_id.in_(exception_ids))
            )
            .order_by(ReviewEvent.created_at, ReviewEvent.id)
        )
    )
    evidence_ids = {eid for test in policy_tests for eid in test.evidence_ids or []}
    policy_sources = {
        ev.id: (names[ev.document_id], ev.page_number)
        for ev in session.scalars(select(Evidence).where(Evidence.id.in_(evidence_ids)))
        if ev.document_id in names
    }
    return ExportData(
        run,
        documents,
        facts,
        exceptions,
        datetime.now(UTC),
        rows,
        metrics,
        policy_tests,
        events,
        _narratives(session, run_id),
        policy_sources,
        red_flags=red_flags(session, run_id),
    )


def _narratives(session: Session, run_id: uuid.UUID) -> list[NarrativeSection]:
    from app.narrative.service import _live_inputs, current_sections, stale_reason

    rows = [
        r
        for r in current_sections(session, run_id)
        if r.status in {"draft", "accepted"} and r.paragraphs
    ]
    if not rows:
        return []
    active, metrics = _live_inputs(session, run_id)
    return [r for r in rows if stale_reason(r, active, metrics) is None]


def _catalogue_order() -> list[str]:
    from app.extraction.catalog import all_specs

    return [s.key for s in all_specs()]
