"""Dependency-aware change propagation.

When a reviewer changes a fact, everything downstream of it is invalidated and recomputed:

    field ─▶ metrics that read it ─▶ policy rules that test them ─▶ report sections ─▶ approval

Invalidation is visible (stale status, a propagation record) before recomputation replaces it.
Recomputation is deterministic: a metric or rule whose inputs did not actually change comes
back with the same snapshot, and a report section keeps its revision. Any change to a fact
invalidates an existing sign-off: approval covers a content hash, not a run id.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import (
    ChangePropagation,
    ExtractedField,
    Metric,
    MetricStatus,
    PolicyTest,
    ReportSection,
    SignOff,
    SignOffStatus,
    utcnow,
)
from app.review.facts import active_fields
from app.review.lineage import (
    METRIC_INPUTS,
    METRIC_SECTIONS,
    RULES,
    all_sections,
    current_metrics,
    current_policy_tests,
    field_sections,
    metrics_affected_by,
    rule_sections,
    rules_affected_by,
    sections_affected_by,
)


def _hash(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _field_value(row: ExtractedField) -> str | None:
    return (
        row.value_decimal_exact
        or row.value_text
        or (row.value_date.isoformat() if row.value_date else row.raw_value)
    )


# --------------------------------------------------------------------------- report sections


def section_inputs(session: Session, run_id: uuid.UUID) -> dict[str, list[dict[str, Any]]]:
    """Everything each report section shows, as stable (id-free) values."""
    inputs: dict[str, list[dict[str, Any]]] = {key: [] for key in all_sections()}
    for row in active_fields(session, run_id):
        for section in field_sections(row.field_key):
            inputs.setdefault(section, []).append(
                {
                    "type": "field",
                    "key": row.field_key,
                    "period": row.period,
                    "entity": row.entity,
                    "value": _field_value(row),
                    "status": row.validation_status.value,
                    "evidence_id": row.evidence_id,
                }
            )
    for metric in current_metrics(session, run_id):
        for section in METRIC_SECTIONS.get(metric.metric_key, ()):
            inputs.setdefault(section, []).append(
                {
                    "type": "metric",
                    "key": metric.metric_key,
                    "value": metric.exact_value,
                    "status": metric.calculation_status or metric.status.value,
                    "snapshot_hash": metric.snapshot_hash,
                }
            )
    for rule_id, test in sorted(current_policy_tests(session, run_id).items()):
        for section in rule_sections(rule_id):
            inputs.setdefault(section, []).append(
                {
                    "type": "policy",
                    "key": rule_id,
                    "value": test.outcome.value,
                    "source": test.source,
                    "actor": test.actor,
                }
            )
    for values in inputs.values():
        values.sort(key=lambda item: json.dumps(item, sort_keys=True, default=str))
    return inputs


def refresh_sections(session: Session, run_id: uuid.UUID) -> dict[str, list[str]]:
    """Recompute every section's inputs; bump the revision of each one that changed."""
    existing = {
        row.section_key: row
        for row in session.scalars(select(ReportSection).where(ReportSection.run_id == run_id))
    }
    changed: list[str] = []
    for key, values in section_inputs(session, run_id).items():
        digest = _hash(values)
        row = existing.get(key)
        if row is None:
            session.add(
                ReportSection(
                    run_id=run_id,
                    section_key=key,
                    revision=1,
                    status="fresh",
                    inputs_hash=digest,
                    inputs=values,
                )
            )
            continue
        if row.inputs_hash != digest:
            row.revision += 1
            row.inputs_hash = digest
            row.inputs = values
            changed.append(key)
        row.status = "fresh"
        row.invalidated_reason = None
    session.flush()
    return {"recomputed": sorted(changed)}


def invalidate_sections(
    session: Session, run_id: uuid.UUID, keys: Iterable[str], reason: str
) -> list[str]:
    wanted = sorted(set(keys))
    if wanted:
        session.execute(
            update(ReportSection)
            .where(ReportSection.run_id == run_id, ReportSection.section_key.in_(wanted))
            .values(status="stale", invalidated_reason=reason, updated_at=utcnow())
        )
    return wanted


# --------------------------------------------------------------------------- approval


def invalidate_sign_offs(session: Session, run_id: uuid.UUID, reason: str) -> list[str]:
    rows = list(
        session.scalars(
            select(SignOff).where(SignOff.run_id == run_id, SignOff.status == SignOffStatus.ACTIVE)
        )
    )
    for row in rows:
        row.status = SignOffStatus.INVALIDATED
        row.closed_at = utcnow()
        row.closed_reason = reason
    session.flush()
    return [str(row.id) for row in rows]


# --------------------------------------------------------------------------- propagation


def propagate_change(
    session: Session,
    run_id: uuid.UUID,
    changed_field_keys: Iterable[str],
    *,
    trigger_event_id: uuid.UUID | None,
    reason: str,
) -> ChangePropagation:
    """Invalidate and recompute everything downstream of the changed fields."""
    from app.calculations.service import refresh_run_metrics
    from app.review.policy import evaluate_policies

    changed_fields = sorted(set(changed_field_keys))
    before_metrics = {m.metric_key: m for m in current_metrics(session, run_id)}
    affected_metrics = metrics_affected_by(changed_fields, before_metrics.values())

    # 1. Invalidate: the affected metrics' current revisions are stale until recomputed.
    if affected_metrics:
        session.execute(
            update(Metric)
            .where(
                Metric.run_id == run_id,
                Metric.metric_key.in_(sorted(affected_metrics)),
                Metric.snapshot_hash.is_not(None),
            )
            .values(freshness_status="stale", status=MetricStatus.STALE)
        )
    affected_rules = rules_affected_by(changed_fields, affected_metrics)
    affected_sections = sections_affected_by(changed_fields, affected_metrics, affected_rules)
    invalidate_sections(session, run_id, affected_sections, reason)
    session.flush()

    # 2. Recompute metrics. Identical snapshots are re-activated, not duplicated.
    refresh_run_metrics(session, run_id)
    after_metrics = {m.metric_key: m for m in current_metrics(session, run_id)}
    changed_metrics = sorted(
        key
        for key in affected_metrics | set(after_metrics)
        if (before_metrics.get(key) and before_metrics[key].snapshot_hash)
        != (after_metrics.get(key) and after_metrics[key].snapshot_hash)
    )

    # 3. Re-evaluate the affected rules (and any rule fed by a metric that really changed).
    rules_to_check = affected_rules | rules_affected_by((), changed_metrics)
    policy_report = evaluate_policies(session, run_id, rules_to_check)
    changed_rules = sorted(rule for rule, item in policy_report.items() if item["changed"])

    # 4. Recompute report sections; bump revisions where what they show changed.
    section_report = refresh_sections(session, run_id)
    # AI-written analysis that cites a changed fact or calculation is withdrawn from the note.
    from app.narrative.service import refresh_staleness

    narrative_stale = refresh_staleness(session, run_id)

    # 5. Approval covers the content it saw: any change to a fact invalidates it.
    invalidated = invalidate_sign_offs(session, run_id, reason) if changed_fields else []

    record = ChangePropagation(
        run_id=run_id,
        trigger_event_id=trigger_event_id,
        changed_fields=changed_fields,
        effects={
            "reason": reason,
            "metrics": {"affected": sorted(affected_metrics), "changed": changed_metrics},
            "policies": {"affected": sorted(rules_to_check), "changed": changed_rules},
            "sections": {
                "affected": sorted(affected_sections),
                "changed": section_report["recomputed"],
            },
            "sign_offs_invalidated": invalidated,
            "narrative_stale": narrative_stale,
        },
    )
    session.add(record)
    session.flush()
    return record


def stale_metrics(session: Session, run_id: uuid.UUID) -> list[str]:
    """Metric keys with no fresh revision (invalidated and not yet recomputed)."""
    keys = set(session.scalars(select(Metric.metric_key).where(Metric.run_id == run_id)))
    fresh = {m.metric_key for m in current_metrics(session, run_id)}
    return sorted(keys - fresh)


def stale_sections(session: Session, run_id: uuid.UUID) -> list[str]:
    return sorted(
        session.scalars(
            select(ReportSection.section_key).where(
                ReportSection.run_id == run_id, ReportSection.status == "stale"
            )
        )
    )


def stale_policies(session: Session, run_id: uuid.UUID) -> list[str]:
    evaluated = set(session.scalars(select(PolicyTest.rule_id).where(PolicyTest.run_id == run_id)))
    return sorted(evaluated - set(current_policy_tests(session, run_id)))


__all__ = [
    "METRIC_INPUTS",
    "RULES",
    "invalidate_sign_offs",
    "propagate_change",
    "refresh_sections",
    "stale_metrics",
    "stale_policies",
    "stale_sections",
]
