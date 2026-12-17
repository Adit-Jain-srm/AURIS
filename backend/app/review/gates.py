"""When a run must stop for a person (the workflow's human-review interrupt).

A run is interrupted while any of these is open:

* **missing_evidence**: a blocking exception about a value with no usable source (missing
  mandatory field, a blank placeholder, a redacted value, an extraction error);
* **material_conflict**: a blocking or critical disagreement between sources, a failed
  cross-check or mixed accounting bases;
* **stale_data**: a snapshot, rating or exposure figure older than the appraisal allows, or a
  metric that was invalidated and has not been recomputed;
* **uncertain_policy**: a rule whose current outcome is manual review.

Gates are computed from the database every time, so a reviewer's correction is seen as soon
as the workflow is resumed, including after a server restart.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ExceptionKind, ExceptionStatus, ReviewException, Severity

MISSING_EVIDENCE = "missing_evidence"
MATERIAL_CONFLICT = "material_conflict"
STALE_DATA = "stale_data"
UNCERTAIN_POLICY = "uncertain_policy"
BLOCKING_OTHER = "blocking_exception"

_MISSING_KINDS = {
    ExceptionKind.MISSING_FIELD,
    ExceptionKind.PLACEHOLDER,
    ExceptionKind.REDACTED_VALUE,
    ExceptionKind.EXTRACTION_ERROR,
}
_CONFLICT_KINDS = {
    ExceptionKind.SOURCE_CONFLICT,
    ExceptionKind.VALIDATION_FAILURE,
    ExceptionKind.BASIS_MISMATCH,
}
_MATERIAL = {Severity.BLOCKING, Severity.CRITICAL}


def gate_category(exception: ReviewException) -> str | None:
    """Which interrupt an open exception triggers, or None if it can wait for sign-off."""
    if exception.status != ExceptionStatus.OPEN:
        return None
    if exception.kind in _MISSING_KINDS and exception.severity == Severity.BLOCKING:
        return MISSING_EVIDENCE
    if exception.kind in _CONFLICT_KINDS and exception.severity in _MATERIAL:
        return MATERIAL_CONFLICT
    if exception.kind == ExceptionKind.STALE_DATA and exception.severity != Severity.INFORMATIONAL:
        return STALE_DATA
    if exception.kind == ExceptionKind.POLICY_UNCERTAIN:
        return UNCERTAIN_POLICY
    if exception.severity == Severity.BLOCKING:
        return BLOCKING_OTHER
    return None


def open_gates(session: Session, run_id: uuid.UUID) -> list[dict[str, Any]]:
    """Everything that keeps the run interrupted, most serious first."""
    from app.review.propagation import stale_metrics

    gates: list[dict[str, Any]] = []
    exceptions = session.scalars(
        select(ReviewException).where(
            ReviewException.run_id == run_id, ReviewException.status == ExceptionStatus.OPEN
        )
    )
    for row in exceptions:
        category = gate_category(row)
        if category is None:
            continue
        gates.append(
            {
                "category": category,
                "exception_id": str(row.id),
                "kind": row.kind.value,
                "severity": row.severity.value,
                "field_key": row.field_key,
                "rule_id": (row.details or {}).get("rule_id"),
                "title": row.title,
            }
        )
    # Uncertain policy outcomes surface through their policy_uncertain exceptions (one per
    # manual-review rule, kept in step by app.review.policy.sync_policy_exceptions), so a
    # reviewer who defers a rule with a reason is not asked again until its inputs change.
    for key in stale_metrics(session, run_id):
        gates.append(
            {
                "category": STALE_DATA,
                "exception_id": None,
                "kind": "stale_metric",
                "severity": Severity.CRITICAL.value,
                "field_key": None,
                "rule_id": None,
                "title": f"{key} was invalidated and has not been recomputed",
            }
        )
    order = {
        MISSING_EVIDENCE: 0,
        MATERIAL_CONFLICT: 1,
        BLOCKING_OTHER: 2,
        STALE_DATA: 3,
        UNCERTAIN_POLICY: 4,
    }
    severity = {s.value: i for i, s in enumerate(Severity)}
    gates.sort(key=lambda g: (order[g["category"]], severity.get(g["severity"], 9), g["title"]))
    return gates


def summarize(gates: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for gate in gates:
        counts[gate["category"]] = counts.get(gate["category"], 0) + 1
    return counts
