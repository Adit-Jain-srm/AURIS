"""Evidence-to-outcome lineage and the dependency map used for change propagation.

    source (evidence) ─▶ field ─▶ formula ─▶ metric ─▶ policy test ─▶ report section
                           └───────────────────────────▶ policy test
                           └────────────────────────────────────────▶ report section

The static maps below say which inputs *can* feed each metric, rule and section, so a change
to a field that is missing today (and so absent from any stored lineage) still invalidates
what depends on it. Stored lineage (metric inputs, policy inputs) adds the concrete rows.
"""

from __future__ import annotations

import uuid
from collections import deque
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.calculations.anchor import ANCHOR_INPUTS
from app.extraction.catalog import all_specs, get_spec
from app.models import Document, Evidence, ExtractedField, Metric, MetricStatus, PolicyTest
from app.review.facts import active_fields

_SHARES = ("capital.pre_offer_shares", "issue.fresh_issue_shares", "capital.post_offer_shares")
_BANDS = ("issue.price_band_low", "issue.price_band_high")

# metric key -> every field key the calculation service may read for it
METRIC_INPUTS: dict[str, tuple[str, ...]] = {
    "financial.revenue_growth": ("fin.revenue_from_operations",),
    "financial.pat_growth": ("fin.pat",),
    "financial.ebitda_margin": ("kpi.ebitda", "fin.revenue_from_operations"),
    "financial.pat_margin_total_income": ("fin.pat", "fin.total_income"),
    "financial.roe_average_equity": ("fin.pat", "fin.total_equity"),
    "financial.debt_to_equity": (
        "fin.borrowings_long_term",
        "fin.borrowings_short_term",
        "fin.total_equity",
    ),
    "capital.post_issue_shares": _SHARES,
    "holding.free_float_pct": (*_SHARES, "holding.free_float_shares"),
    "holding.bank_post_issue_pct": (
        *_SHARES,
        "holding.bank_existing_shares",
        "holding.bank_proposed_allotment_shares",
    ),
    "valuation.post_issue_market_cap_floor": (*_SHARES, *_BANDS),
    "valuation.post_issue_market_cap_cap": (*_SHARES, *_BANDS),
    "valuation.pe_floor_diluted": ("fin.eps_diluted", *_BANDS),
    "valuation.pe_cap_diluted": ("fin.eps_diluted", *_BANDS),
    "anchor.largest_allocation_pct": ANCHOR_INPUTS,
    "anchor.allocation_crore": ANCHOR_INPUTS,
}

# rule id -> (criterion, field keys, metric keys)
RULES: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "R01": (
        "Credit rating of at least BBB- with a stable outlook",
        (
            "rating.long_term",
            "rating.outlook",
            "rating.agency",
            "rating.date",
            "policy.mainboard.rating_min",
            "policy.mainboard.rating_outlook",
        ),
        (),
    ),
    "R02": (
        "Post-issue market capitalisation of ₹2,000 crore",
        ("policy.mainboard.post_issue_mcap_min",),
        ("valuation.post_issue_market_cap_floor", "valuation.post_issue_market_cap_cap"),
    ),
    "R03": (
        "Profitability for the preceding three years",
        ("fin.pat", "policy.mainboard.profit_years", "policy.mainboard.profit_years_tech"),
        (),
    ),
    "R04": (
        "Post-issue free float of at least 10%",
        ("policy.mainboard.free_float_min_pct",),
        ("holding.free_float_pct",),
    ),
    "R05": (
        "Bank holding below 1%",
        ("policy.mainboard.bank_holding_max_pct",),
        ("holding.bank_post_issue_pct",),
    ),
    "R06": (
        "₹50 crore industry / group allotment concentration",
        (
            "exposure.capital_market_total",
            "policy.mainboard.concentration_max",
            "holding.bank_proposed_allotment_shares",
            *_BANDS,
        ),
        (),
    ),
    "R07": (
        "5% stop-loss from the acquisition price",
        ("policy.stop_loss.pct", "policy.stop_loss.basis"),
        (),
    ),
}

POLICY_SECTION = "Compliance: Policy checks"
IC_POLICY_SECTION = "IC Note: Policy compliance"

METRIC_SECTIONS: dict[str, tuple[str, ...]] = {
    "financial.revenue_growth": ("IC Note: Key Financial Numbers",),
    "financial.pat_growth": ("IC Note: Key Financial Numbers",),
    "financial.ebitda_margin": ("IC Note: Key Financial Numbers",),
    "financial.pat_margin_total_income": ("IC Note: Key Financial Numbers",),
    "financial.roe_average_equity": ("IC Note: Key Financial Numbers",),
    "financial.debt_to_equity": ("IC Note: Key Financial Numbers",),
    "capital.post_issue_shares": ("IPO Summary: Post Issue Equity Shares",),
    "holding.free_float_pct": ("IPO Summary: Post-issue free float",),
    "holding.bank_post_issue_pct": ("IC Note: Bank holding",),
    "valuation.post_issue_market_cap_floor": ("IPO Summary: Post Issue Market Cap",),
    "valuation.post_issue_market_cap_cap": ("IPO Summary: Post Issue Market Cap",),
    "valuation.pe_floor_diluted": ("IPO Summary: P/E at Lower Band", "IC Note: Valuation"),
    "valuation.pe_cap_diluted": ("IPO Summary: P/E at Upper Band", "IC Note: Valuation"),
    "anchor.largest_allocation_pct": ("IPO Summary: Anchor", "IC Note: Anchor"),
    "anchor.allocation_crore": ("IPO Summary: Anchor", "IC Note: Anchor"),
    "exposure.headroom_internal_pct": ("IPO Summary: Limits", "IC Note: Limits"),
    "exposure.headroom_regulatory_pct": ("IPO Summary: Limits", "IC Note: Limits"),
    "exposure.headroom_internal_crore": ("IPO Summary: Limits", "IC Note: Limits"),
    "exposure.headroom_regulatory_crore": ("IPO Summary: Limits", "IC Note: Limits"),
}


def field_sections(field_key: str) -> tuple[str, ...]:
    try:
        spec = get_spec(field_key)
    except KeyError:
        return ()
    return tuple(s.strip() for s in spec.section.split(";") if s.strip())


def rule_sections(rule_id: str) -> tuple[str, ...]:
    return (POLICY_SECTION, IC_POLICY_SECTION)


def all_sections() -> list[str]:
    keys: set[str] = {POLICY_SECTION, IC_POLICY_SECTION}
    for spec in all_specs():
        keys.update(field_sections(spec.key))
    for sections in METRIC_SECTIONS.values():
        keys.update(sections)
    return sorted(keys)


# --------------------------------------------------------------------------- impact


def metrics_affected_by(field_keys: Iterable[str], stored: Iterable[Metric] = ()) -> set[str]:
    changed = set(field_keys)
    affected = {key for key, inputs in METRIC_INPUTS.items() if changed & set(inputs)}
    for metric in stored:
        if any(item.get("field_key") in changed for item in metric.inputs or []):
            affected.add(metric.metric_key)
    return affected


def rules_affected_by(field_keys: Iterable[str], metric_keys: Iterable[str]) -> set[str]:
    fields, metrics = set(field_keys), set(metric_keys)
    return {
        rule
        for rule, (_c, rule_fields, rule_metrics) in RULES.items()
        if fields & set(rule_fields) or metrics & set(rule_metrics)
    }


def sections_affected_by(
    field_keys: Iterable[str], metric_keys: Iterable[str], rule_ids: Iterable[str]
) -> set[str]:
    sections: set[str] = set()
    for key in field_keys:
        sections.update(field_sections(key))
    for key in metric_keys:
        sections.update(METRIC_SECTIONS.get(key, ()))
    for rule in rule_ids:
        sections.update(rule_sections(rule))
    return sections


# --------------------------------------------------------------------------- current state


def current_metrics(session: Session, run_id: uuid.UUID) -> list[Metric]:
    """The fresh revision of each metric (the one the run relies on)."""
    rows = list(
        session.scalars(
            select(Metric)
            .where(Metric.run_id == run_id)
            .order_by(Metric.metric_key, Metric.revision, Metric.computed_at)
        )
    )
    latest: dict[str, Metric] = {}
    for row in rows:
        if row.freshness_status == "stale" or row.status == MetricStatus.STALE:
            continue
        latest[row.metric_key] = row
    return list(latest.values())


def current_policy_tests(session: Session, run_id: uuid.UUID) -> dict[str, PolicyTest]:
    """Per rule: the fresh reviewer determination if there is one, else the engine result."""
    rows = list(
        session.scalars(
            select(PolicyTest)
            .where(PolicyTest.run_id == run_id, PolicyTest.freshness_status == "fresh")
            .order_by(PolicyTest.rule_id, PolicyTest.evaluated_at, PolicyTest.id)
        )
    )
    current: dict[str, PolicyTest] = {}
    for row in rows:
        held = current.get(row.rule_id)
        if held is None or row.source == "reviewer" or held.source != "reviewer":
            current[row.rule_id] = row
    return current


# --------------------------------------------------------------------------- graph


def build_lineage(session: Session, run_id: uuid.UUID) -> dict[str, Any]:
    """The run's lineage graph: nodes and directed edges, source first."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: set[tuple[str, str, str]] = set()

    def node(node_id: str, kind: str, label: str, **data: Any) -> str:
        nodes.setdefault(node_id, {"id": node_id, "type": kind, "label": label, **data})
        return node_id

    fields = active_fields(session, run_id)
    evidence_ids = {f.evidence_id for f in fields if f.evidence_id}
    evidence = (
        {e.id: e for e in session.scalars(select(Evidence).where(Evidence.id.in_(evidence_ids)))}
        if evidence_ids
        else {}
    )
    doc_ids = {e.document_id for e in evidence.values()}
    names = (
        {
            d.id: d.filename
            for d in session.scalars(select(Document).where(Document.id.in_(doc_ids)))
        }
        if doc_ids
        else {}
    )
    fields_by_key: dict[str, list[ExtractedField]] = {}
    for row in fields:
        fields_by_key.setdefault(row.field_key, []).append(row)
        value = (
            row.value_decimal_exact
            or row.value_text
            or (row.value_date.isoformat() if row.value_date else row.raw_value)
        )
        field_node = node(
            f"field:{row.id}",
            "field",
            row.field_key,
            field_key=row.field_key,
            value=value,
            unit=row.normalized_unit,
            period=row.period,
            entity=row.entity,
            status=row.validation_status.value,
            reviewed=bool((row.details or {}).get("review")),
            supersedes_id=str(row.supersedes_id) if row.supersedes_id else None,
        )
        if row.evidence_id:
            ev = evidence.get(row.evidence_id)
            source = node(
                f"source:{row.evidence_id}",
                "source",
                f"{names.get(ev.document_id, 'document') if ev else 'evidence'}"
                f" p.{ev.page_number if ev else row.page_number}",
                evidence_id=row.evidence_id,
                document_id=str(ev.document_id) if ev else None,
                page=ev.page_number if ev else row.page_number,
                text=(ev.text[:200] if ev else None),
            )
            edges.add((source, field_node, "cites"))
        for section in field_sections(row.field_key):
            edges.add((field_node, node(f"section:{section}", "section", section), "reports"))

    metrics = current_metrics(session, run_id)
    metric_nodes: dict[str, str] = {}
    for metric in metrics:
        formula_id = metric.formula_id or metric.formula
        formula = node(
            f"formula:{formula_id}",
            "formula",
            formula_id,
            formula_version=metric.formula_version,
            engine_version=metric.engine_version,
        )
        metric_node = node(
            f"metric:{metric.id}",
            "metric",
            metric.metric_key,
            metric_key=metric.metric_key,
            value=metric.exact_value,
            unit=metric.unit,
            status=metric.calculation_status or metric.status.value,
            freshness=metric.freshness_status,
            revision=metric.revision,
        )
        metric_nodes[metric.metric_key] = metric_node
        edges.add((formula, metric_node, "computes"))
        linked = False
        for item in metric.inputs or []:
            field_id = item.get("field_id")
            if field_id and f"field:{field_id}" in nodes:
                edges.add((f"field:{field_id}", formula, "input"))
                linked = True
        if not linked:  # blocked: show which inputs it is waiting for
            for key in METRIC_INPUTS.get(metric.metric_key, ()):
                for row in fields_by_key.get(key, []):
                    edges.add((f"field:{row.id}", formula, "input"))
        for section in METRIC_SECTIONS.get(metric.metric_key, ()):
            edges.add((metric_node, node(f"section:{section}", "section", section), "reports"))

    for rule_id, test in sorted(current_policy_tests(session, run_id).items()):
        criterion, rule_fields, rule_metrics = RULES.get(rule_id, ("", (), ()))
        policy_node = node(
            f"policy:{test.id}",
            "policy",
            f"{rule_id} {criterion}".strip(),
            rule_id=rule_id,
            outcome=test.outcome.value,
            source=test.source,
            actor=test.actor,
        )
        for key in rule_metrics:
            if key in metric_nodes:
                edges.add((metric_nodes[key], policy_node, "tests"))
        for key in rule_fields:
            for row in fields_by_key.get(key, []):
                edges.add((f"field:{row.id}", policy_node, "tests"))
        for section in rule_sections(rule_id):
            edges.add((policy_node, node(f"section:{section}", "section", section), "reports"))

    return {
        "nodes": sorted(nodes.values(), key=lambda n: (_ORDER[n["type"]], n["label"])),
        "edges": [{"from": a, "to": b, "relation": r} for a, b, r in sorted(edges)],
    }


_ORDER = {"source": 0, "field": 1, "formula": 2, "metric": 3, "policy": 4, "section": 5}


def focus(graph: dict[str, Any], node_id: str) -> dict[str, Any]:
    """The part of the graph upstream and downstream of one node."""
    if node_id not in {n["id"] for n in graph["nodes"]}:
        return {"nodes": [], "edges": []}
    down: dict[str, list[str]] = {}
    up: dict[str, list[str]] = {}
    for edge in graph["edges"]:
        down.setdefault(edge["from"], []).append(edge["to"])
        up.setdefault(edge["to"], []).append(edge["from"])

    def walk(links: dict[str, list[str]]) -> set[str]:
        seen, queue = {node_id}, deque([node_id])
        while queue:
            for nxt in links.get(queue.popleft(), []):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        return seen

    keep = walk(down) | walk(up)
    return {
        "nodes": [n for n in graph["nodes"] if n["id"] in keep],
        "edges": [e for e in graph["edges"] if e["from"] in keep and e["to"] in keep],
    }
