"""Conservative policy evaluation for R01–R07.

No rule definition has been confirmed against the approved Investment Policy yet
(Docs/contracts/policy-rules.md), and *an unresolved rule must never pass*. So the engine
records every rule as **manual_review**, with the actual inputs, the threshold read from the
policy, an indicative comparison where one is possible, and what is still unresolved. A person
then records the outcome (pass / fail / conditional) as a separate reviewer determination.

Evaluation is idempotent: a rule is re-evaluated only when its inputs change (by hash). When
they change, the previous engine result *and any reviewer determination on it* become stale,
so a person must decide again on the new inputs.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import (
    Document,
    Evidence,
    ExceptionKind,
    ExceptionStatus,
    ExtractedField,
    PolicyOutcome,
    PolicyTest,
    ReviewException,
    Severity,
    utcnow,
)
from app.review.facts import active_fields
from app.review.lineage import RULES, current_metrics

ENGINE_SOURCE = "engine"
REVIEWER_SOURCE = "reviewer"

_UNRESOLVED = {
    "R01": (
        "rating scale mapping across agencies; whether a non-stable outlook passes; "
        "maximum rating age"
    ),
    "R02": "operator (> or >=) and which price (lower band, upper band or final issue price)",
    "R03": "definition of profit (PAT or PBT, consolidated or standalone) and the tech-led rule",
    "R04": "definition of free float (public holders, lock-in, denominator)",
    "R05": "denominator and scope (post-issue shares or offer size; group holdings)",
    "R06": "industry classification and issuer-to-group mapping",
    "R07": "stage of application; before acquisition there is no acquisition price",
}

_THRESHOLD = {
    "R01": ("policy.mainboard.rating_min", ">="),
    "R02": ("policy.mainboard.post_issue_mcap_min", ">="),
    "R03": ("policy.mainboard.profit_years", ">="),
    "R04": ("policy.mainboard.free_float_min_pct", ">="),
    "R05": ("policy.mainboard.bank_holding_max_pct", "<"),
    "R06": ("policy.mainboard.concentration_max", "<="),
    "R07": ("policy.stop_loss.pct", "<="),
}


def _value(row: ExtractedField) -> str:
    if row.value_decimal_exact is not None:
        return row.value_decimal_exact
    if row.value_text is not None:
        return row.value_text
    if row.value_date is not None:
        return row.value_date.isoformat()
    return row.raw_value


def _hash(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _indicative(rule_id: str, threshold: str | None, metrics: dict[str, str | None]) -> str:
    """A comparison for the reviewer's convenience. Never an outcome."""
    try:
        limit = Decimal(threshold) if threshold is not None else None
    except ArithmeticError:
        limit = None
    if limit is None:
        return ""
    if rule_id == "R02":
        values = [
            Decimal(v)
            for k in (
                "valuation.post_issue_market_cap_floor",
                "valuation.post_issue_market_cap_cap",
            )
            if (v := metrics.get(k)) is not None
        ]
        if values:
            low, high = min(values), max(values)
            return (
                f"Indicative only: post-issue market cap {low}–{high} crore against {limit} crore."
            )
    if rule_id in {"R04", "R05"}:
        key = "holding.free_float_pct" if rule_id == "R04" else "holding.bank_post_issue_pct"
        value = metrics.get(key)
        if value is not None:
            return f"Indicative only: {value}% against {limit}%."
    return ""


def _rule_inputs(
    rule_id: str,
    fields_by_key: dict[str, list[ExtractedField]],
    metrics_by_key: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str], list[str], list[str]]:
    _criterion, field_keys, metric_keys = RULES[rule_id]
    inputs: list[dict[str, Any]] = []
    evidence_ids: list[str] = []
    metric_ids: list[str] = []
    missing: list[str] = []
    for key in field_keys:
        rows = fields_by_key.get(key, [])
        if not rows:
            missing.append(key)
        for row in rows:
            inputs.append(
                {
                    "type": "field",
                    "key": key,
                    "id": str(row.id),
                    "value": _value(row),
                    "unit": row.normalized_unit,
                    "period": row.period,
                    "status": row.validation_status.value,
                    "evidence_id": row.evidence_id,
                }
            )
            if row.evidence_id:
                evidence_ids.append(row.evidence_id)
    for key in metric_keys:
        metric = metrics_by_key.get(key)
        if metric is None:
            missing.append(key)
            continue
        inputs.append(
            {
                "type": "metric",
                "key": key,
                "id": str(metric.id),
                "value": metric.exact_value,
                "unit": metric.unit,
                "status": metric.calculation_status or metric.status.value,
                "snapshot_hash": metric.snapshot_hash,
            }
        )
        metric_ids.append(str(metric.id))
        if metric.exact_value is None:
            missing.append(f"{key} (blocked)")
    return inputs, sorted(set(evidence_ids)), metric_ids, missing


def _policy_version(session: Session, evidence_ids: Iterable[str]) -> str:
    shas = set()
    for evidence_id in evidence_ids:
        evidence = session.get(Evidence, evidence_id)
        if evidence is None:
            continue
        document = session.get(Document, evidence.document_id)
        if document is not None and document.doc_type.value == "investment_policy":
            shas.add(document.sha256[:12])
    return "draft-1" + (f"@{sorted(shas)[0]}" if shas else "")


def evaluate_policies(
    session: Session, run_id: uuid.UUID, rules: Iterable[str] | None = None
) -> dict[str, dict[str, Any]]:
    """Evaluate the given rules (all by default). Returns, per rule, whether it changed."""
    wanted = sorted(set(rules) if rules is not None else set(RULES))
    fields_by_key: dict[str, list[ExtractedField]] = {}
    for row in active_fields(session, run_id):
        fields_by_key.setdefault(row.field_key, []).append(row)
    metrics_by_key = {m.metric_key: m for m in current_metrics(session, run_id)}
    report: dict[str, dict[str, Any]] = {}
    for rule_id in wanted:
        criterion, _f, _m = RULES[rule_id]
        inputs, evidence_ids, metric_ids, missing = _rule_inputs(
            rule_id, fields_by_key, metrics_by_key
        )
        input_hash = _hash([{k: v for k, v in item.items() if k != "id"} for item in inputs])
        current = session.scalar(
            select(PolicyTest).where(
                PolicyTest.run_id == run_id,
                PolicyTest.rule_id == rule_id,
                PolicyTest.source == ENGINE_SOURCE,
                PolicyTest.freshness_status == "fresh",
            )
        )
        if current is not None and current.input_hash == input_hash:
            report[rule_id] = {"changed": False, "policy_test_id": str(current.id)}
            continue
        # Inputs changed: the old evaluation and every determination made on it are stale.
        session.execute(
            update(PolicyTest)
            .where(
                PolicyTest.run_id == run_id,
                PolicyTest.rule_id == rule_id,
                PolicyTest.freshness_status == "fresh",
            )
            .values(freshness_status="stale")
        )
        threshold_key, operator = _THRESHOLD[rule_id]
        threshold_rows = fields_by_key.get(threshold_key, [])
        threshold = _value(threshold_rows[0]) if threshold_rows else None
        metric_values = {item["key"]: item["value"] for item in inputs if item["type"] == "metric"}
        actual = "; ".join(
            f"{item['key']}={item['value']}"
            for item in inputs
            if not item["key"].startswith("policy.")
        )
        parts = [
            f"{criterion}.",
            "Manual review: the rule definition is not confirmed against the approved "
            f"Investment Policy ({_UNRESOLVED[rule_id]}).",
        ]
        if missing:
            parts.append("Missing inputs: " + ", ".join(sorted(missing)) + ".")
        indicative = _indicative(rule_id, threshold, metric_values)
        if indicative:
            parts.append(indicative)
        evaluation = PolicyTest(
            run_id=run_id,
            rule_id=rule_id,
            rule_version=_policy_version(session, evidence_ids),
            clause=criterion,
            operator=operator,
            threshold=threshold or "not extracted",
            actual_value=actual or None,
            outcome=PolicyOutcome.MANUAL_REVIEW,
            evidence_ids=evidence_ids,
            metric_ids=metric_ids,
            explanation=" ".join(parts),
            source=ENGINE_SOURCE,
            freshness_status="fresh",
            input_hash=input_hash,
            inputs=inputs,
        )
        session.add(evaluation)
        session.flush()
        report[rule_id] = {"changed": True, "policy_test_id": str(evaluation.id)}
    sync_policy_exceptions(session, run_id)
    return report


def sync_policy_exceptions(session: Session, run_id: uuid.UUID) -> None:
    """One open `policy_uncertain` exception per rule whose current outcome is manual review."""
    from app.review.lineage import current_policy_tests

    current = current_policy_tests(session, run_id)
    rows = list(
        session.scalars(
            select(ReviewException).where(
                ReviewException.run_id == run_id,
                ReviewException.kind == ExceptionKind.POLICY_UNCERTAIN,
            )
        )
    )
    open_rows = {
        (row.details or {}).get("rule_id"): row
        for row in rows
        if row.status == ExceptionStatus.OPEN
    }
    # A reviewer may defer a rule (waive its exception with a reason): it stays pending and
    # visible, and is raised again only when the rule is re-evaluated on new inputs.
    deferred = {
        (row.details or {}).get("policy_test_id")
        for row in rows
        if row.status == ExceptionStatus.WAIVED
    }
    for rule_id, test in current.items():
        uncertain = test.outcome == PolicyOutcome.MANUAL_REVIEW
        existing = open_rows.get(rule_id)
        if uncertain and existing is None and str(test.id) not in deferred:
            session.add(
                ReviewException(
                    run_id=run_id,
                    kind=ExceptionKind.POLICY_UNCERTAIN,
                    severity=Severity.CRITICAL,
                    status=ExceptionStatus.OPEN,
                    field_key=None,
                    title=f"{rule_id}: policy outcome needs a reviewer decision",
                    detail=test.explanation,
                    evidence_ids=list(test.evidence_ids or []),
                    candidate_ids=[],
                    details={"rule_id": rule_id, "policy_test_id": str(test.id)},
                )
            )
        elif existing is not None and not uncertain:
            existing.status = ExceptionStatus.RESOLVED
            existing.resolved_at = utcnow()
        elif existing is not None:
            existing.details = {**(existing.details or {}), "policy_test_id": str(test.id)}
            existing.detail = test.explanation
            existing.evidence_ids = list(test.evidence_ids or [])
    session.flush()


def record_determination(
    session: Session,
    run_id: uuid.UUID,
    rule_id: str,
    outcome: PolicyOutcome,
    actor: str,
    rationale: str,
) -> PolicyTest:
    """A person's decision on a rule, stored next to (never over) the engine evaluation."""
    engine = session.scalar(
        select(PolicyTest).where(
            PolicyTest.run_id == run_id,
            PolicyTest.rule_id == rule_id,
            PolicyTest.source == ENGINE_SOURCE,
            PolicyTest.freshness_status == "fresh",
        )
    )
    if engine is None:
        raise LookupError(f"{rule_id} has not been evaluated for this run")
    session.execute(
        update(PolicyTest)
        .where(
            PolicyTest.run_id == run_id,
            PolicyTest.rule_id == rule_id,
            PolicyTest.source == REVIEWER_SOURCE,
            PolicyTest.freshness_status == "fresh",
        )
        .values(freshness_status="stale")
    )
    row = PolicyTest(
        run_id=run_id,
        rule_id=rule_id,
        rule_version=engine.rule_version,
        clause=engine.clause,
        operator=engine.operator,
        threshold=engine.threshold,
        actual_value=engine.actual_value,
        outcome=outcome,
        evidence_ids=list(engine.evidence_ids or []),
        metric_ids=list(engine.metric_ids or []),
        explanation=f"Reviewer determination by {actor}: {rationale}",
        source=REVIEWER_SOURCE,
        actor=actor,
        supersedes_id=engine.id,
        freshness_status="fresh",
        input_hash=engine.input_hash,
        inputs=engine.inputs,
    )
    session.add(row)
    session.flush()
    sync_policy_exceptions(session, run_id)
    return row
