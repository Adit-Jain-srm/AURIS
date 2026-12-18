"""Maker-checker sign-off and the final release gate.

    maker submits ─▶ authorised checker (not the maker) approves ─▶ release
          ▲                         │ rejects
          └─────────────────────────┘

* Each sign-off covers a **content hash** of what was reviewed: the active facts, the fresh
  metrics, the current policy outcomes, the exceptions' statuses and the report sections. A
  change to any of them invalidates the sign-off (see app.review.propagation), and approval
  or release against an old hash is refused.
* Submission needs the workflow's review gate to be clear and nothing stale.
* Release needs an active approval by an authorised checker on the current hash.
* Policy outcomes are never hidden: pending (manual review) and failed rules are listed in the
  status, the approval summary and the release record. Release does not turn them into passes.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import (
    ExceptionStatus,
    PolicyOutcome,
    ReportSection,
    ReviewAction,
    ReviewEvent,
    ReviewException,
    Run,
    RunStatus,
    Severity,
    SignOff,
    SignOffStage,
    SignOffStatus,
    ValidationStatus,
    utcnow,
)
from app.review.corrections import ReviewConflict, require_actor, require_rationale
from app.review.facts import active_fields, is_reviewer_row
from app.review.gates import open_gates
from app.review.lineage import RULES, current_metrics, current_policy_tests
from app.review.propagation import (
    invalidate_sign_offs,
    stale_metrics,
    stale_policies,
    stale_sections,
)


class NotAuthorized(PermissionError):
    """The actor may not do this (HTTP 403)."""


def content_hash(session: Session, run_id: uuid.UUID) -> str:
    facts = [
        [
            str(f.id),
            f.field_key,
            f.value_decimal_exact or f.value_text or f.raw_value,
            f.validation_status.value,
        ]
        for f in active_fields(session, run_id)
    ]
    metrics = sorted(
        [m.metric_key, m.snapshot_hash, m.freshness_status]
        for m in current_metrics(session, run_id)
    )
    policies = sorted(
        [rule, str(t.id), t.outcome.value, t.source]
        for rule, t in current_policy_tests(session, run_id).items()
    )
    exceptions = sorted(
        [str(e.id), e.status.value]
        for e in session.scalars(select(ReviewException).where(ReviewException.run_id == run_id))
    )
    sections = sorted(
        [s.section_key, s.revision, s.status]
        for s in session.scalars(select(ReportSection).where(ReportSection.run_id == run_id))
    )
    from app.narrative.service import current_sections

    # AI-written analysis the note would show. Only added when there is any, so runs without
    # narrative keep the content hash they were signed off with.
    narrative = sorted(
        [
            s.section_key,
            s.revision,
            s.status,
            s.inputs_hash,
            s.paragraphs,
            s.sources,
            s.provider,
            s.model,
            s.prompt_version,
            s.reviewed_by,
            s.review_rationale,
        ]
        for s in current_sections(session, run_id)
        if s.status in {"draft", "accepted"}
    )
    payload: dict[str, Any] = {
        "facts": facts,
        "metrics": metrics,
        "policies": policies,
        "exceptions": exceptions,
        "sections": sections,
    }
    if narrative:
        payload["narrative"] = narrative
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def policy_summary(session: Session, run_id: uuid.UUID) -> list[dict[str, Any]]:
    """Every rule, including those never evaluated, with its current outcome."""
    current = current_policy_tests(session, run_id)
    rows = []
    for rule_id, (criterion, _f, _m) in RULES.items():
        test = current.get(rule_id)
        outcome = test.outcome.value if test else "not_evaluated"
        rows.append(
            {
                "rule_id": rule_id,
                "criterion": criterion,
                "outcome": outcome,
                "source": test.source if test else None,
                "actor": test.actor if test else None,
                "policy_test_id": str(test.id) if test else None,
                "pending": test is None or test.outcome == PolicyOutcome.MANUAL_REVIEW,
                "failed": test is not None and test.outcome == PolicyOutcome.FAIL,
            }
        )
    return rows


def blockers(session: Session, run: Run) -> list[str]:
    """Why the run cannot be submitted or released yet."""
    reasons: list[str] = []
    if run.status != RunStatus.COMPLETED:
        reasons.append(f"the workflow is {run.status.value}; it must complete its review gate")
    gates = open_gates(session, run.id)
    if gates:
        reasons.append(f"{len(gates)} review item(s) still interrupt the workflow")
    open_blocking = session.scalar(
        select(ReviewException.id)
        .where(
            ReviewException.run_id == run.id,
            ReviewException.status == ExceptionStatus.OPEN,
            ReviewException.severity == Severity.BLOCKING,
        )
        .limit(1)
    )
    if open_blocking is not None and not gates:
        reasons.append("a blocking exception is still open")
    stale = stale_metrics(session, run.id)
    if stale:
        reasons.append("stale metrics: " + ", ".join(stale))
    sections = stale_sections(session, run.id)
    if sections:
        reasons.append("stale report sections: " + ", ".join(sections))
    missing = (set(RULES) - current_policy_tests(session, run.id).keys()) | set(
        stale_policies(session, run.id)
    )
    if missing:
        reasons.append("missing or stale policy evaluations: " + ", ".join(sorted(missing)))
    from app.narrative.service import pending_review

    unreviewed = pending_review(session, run.id)
    if unreviewed:
        reasons.append("AI-generated analysis awaiting analyst review: " + ", ".join(unreviewed))
    unverified = {
        f.field_key
        for f in active_fields(session, run.id)
        if is_reviewer_row(f) and f.validation_status != ValidationStatus.VALID
    }
    if unverified:
        reasons.append("unverified reviewer facts: " + ", ".join(sorted(unverified)))
    return reasons


def _active(session: Session, run_id: uuid.UUID, stage: SignOffStage) -> SignOff | None:
    return session.scalar(
        select(SignOff)
        .where(
            SignOff.run_id == run_id,
            SignOff.stage == stage,
            SignOff.status == SignOffStatus.ACTIVE,
        )
        .order_by(SignOff.created_at.desc())
        .limit(1)
    )


def _authorized(settings: Settings, actor: str) -> bool:
    allowed = {a.strip().casefold() for a in settings.authorized_approvers if a.strip()}
    return actor.casefold() in allowed


def _approval(
    session: Session, settings: Settings, run_id: uuid.UUID, maker: SignOff | None, digest: str
) -> SignOff | None:
    """Only the active submission and its currently authorised checker form an approval."""
    checker = _active(session, run_id, SignOffStage.CHECKER)
    if (
        maker is None
        or maker.content_hash != digest
        or checker is None
        or checker.content_hash != digest
        or checker.parent_id != maker.id
        or maker.actor.casefold() == checker.actor.casefold()
        or not _authorized(settings, checker.actor)
    ):
        return None
    return checker


def _released(session: Session, run_id: uuid.UUID, checker: SignOff | None) -> SignOff | None:
    if checker is None:
        return None
    row = _active(session, run_id, SignOffStage.RELEASE)
    if row and row.parent_id == checker.id and row.content_hash == checker.content_hash:
        return row
    return None


def _event(
    session: Session,
    run: Run,
    action: ReviewAction,
    actor: str,
    rationale: str,
    after: dict[str, Any],
) -> ReviewEvent:
    event = ReviewEvent(
        run_id=run.id,
        actor=actor,
        action=action,
        target_type="run",
        target_id=str(run.id),
        before=None,
        after=after,
        rationale=rationale,
    )
    session.add(event)
    session.flush()
    return event


def _summary(session: Session, run: Run, digest: str) -> dict[str, Any]:
    policies = policy_summary(session, run.id)
    open_exceptions = [
        {"id": str(e.id), "severity": e.severity.value, "kind": e.kind.value, "title": e.title}
        for e in session.scalars(
            select(ReviewException).where(
                ReviewException.run_id == run.id,
                ReviewException.status == ExceptionStatus.OPEN,
            )
        )
    ]
    return {
        "content_hash": digest,
        "policies": policies,
        "pending_policies": [p["rule_id"] for p in policies if p["pending"]],
        "failed_policies": [p["rule_id"] for p in policies if p["failed"]],
        "open_exceptions": open_exceptions,
    }


def submit(session: Session, run: Run, actor: str, rationale: str) -> SignOff:
    actor, rationale = require_actor(actor), require_rationale(rationale)
    reasons = blockers(session, run)
    if reasons:
        raise ReviewConflict("cannot submit: " + "; ".join(reasons))
    for previous in session.scalars(
        select(SignOff).where(SignOff.run_id == run.id, SignOff.status == SignOffStatus.ACTIVE)
    ):
        previous.status = SignOffStatus.SUPERSEDED
        previous.closed_at = utcnow()
        previous.closed_reason = f"new submission by {actor}"
    digest = content_hash(session, run.id)
    summary = _summary(session, run, digest)
    event = _event(session, run, ReviewAction.SUBMIT, actor, rationale, summary)
    row = SignOff(
        run_id=run.id,
        stage=SignOffStage.MAKER,
        actor=actor,
        rationale=rationale,
        content_hash=digest,
        event_id=event.id,
        summary=summary,
    )
    session.add(row)
    session.flush()
    return row


def _checker_preconditions(
    session: Session, settings: Settings, run: Run, actor: str
) -> tuple[SignOff, str]:
    if not _authorized(settings, actor):
        raise NotAuthorized(f"{actor} is not an authorised approver (AURIS_AUTHORIZED_APPROVERS)")
    maker = _active(session, run.id, SignOffStage.MAKER)
    if maker is None:
        raise ReviewConflict("nothing to approve: no active maker submission")
    if maker.actor.casefold() == actor.casefold():
        raise NotAuthorized("the checker must be a different person from the maker")
    digest = content_hash(session, run.id)
    if digest != maker.content_hash:
        maker.status = SignOffStatus.INVALIDATED
        maker.closed_at = utcnow()
        maker.closed_reason = "content changed after submission"
        session.flush()
        raise ReviewConflict("the run changed after it was submitted; the maker must resubmit")
    return maker, digest


def approve(session: Session, settings: Settings, run: Run, actor: str, rationale: str) -> SignOff:
    actor, rationale = require_actor(actor), require_rationale(rationale)
    maker, digest = _checker_preconditions(session, settings, run, actor)
    if _active(session, run.id, SignOffStage.CHECKER) is not None:
        raise ReviewConflict("this submission has already been approved")
    reasons = blockers(session, run)
    if reasons:
        raise ReviewConflict("cannot approve: " + "; ".join(reasons))
    summary = _summary(session, run, digest)
    event = _event(session, run, ReviewAction.APPROVE, actor, rationale, summary)
    row = SignOff(
        run_id=run.id,
        stage=SignOffStage.CHECKER,
        actor=actor,
        rationale=rationale,
        content_hash=digest,
        parent_id=maker.id,
        event_id=event.id,
        summary=summary,
    )
    session.add(row)
    session.flush()
    return row


def reject(session: Session, settings: Settings, run: Run, actor: str, rationale: str) -> SignOff:
    actor, rationale = require_actor(actor), require_rationale(rationale)
    if not _authorized(settings, actor):
        raise NotAuthorized(f"{actor} is not an authorised approver (AURIS_AUTHORIZED_APPROVERS)")
    maker = _active(session, run.id, SignOffStage.MAKER)
    if maker is None:
        raise ReviewConflict("nothing to reject: no active maker submission")
    if maker.actor.casefold() == actor.casefold():
        raise NotAuthorized("the checker must be a different person from the maker")
    _event(
        session,
        run,
        ReviewAction.REJECT,
        actor,
        rationale,
        {"sign_off_id": str(maker.id), "content_hash": maker.content_hash},
    )
    invalidate_sign_offs(session, run.id, f"submission rejected by {actor}")
    maker.status = SignOffStatus.REJECTED
    maker.closed_at = utcnow()
    maker.closed_reason = f"rejected by {actor}: {rationale}"
    session.flush()
    return maker


def release(session: Session, settings: Settings, run: Run, actor: str, rationale: str) -> SignOff:
    actor, rationale = require_actor(actor), require_rationale(rationale)
    digest = content_hash(session, run.id)
    maker = _active(session, run.id, SignOffStage.MAKER)
    approval = _approval(session, settings, run.id, maker, digest)
    if approval is None:
        raise ReviewConflict("release is blocked until an authorised checker approves the run")
    reasons = blockers(session, run)
    if reasons:
        raise ReviewConflict("cannot release: " + "; ".join(reasons))
    existing = _released(session, run.id, approval)
    if existing is not None:
        return existing
    summary = {
        **_summary(session, run, digest),
        "maker": approval.parent_id and str(approval.parent_id),
        "approval_id": str(approval.id),
        "approved_by": approval.actor,
    }
    event = _event(session, run, ReviewAction.RELEASE, actor, rationale, summary)
    row = SignOff(
        run_id=run.id,
        stage=SignOffStage.RELEASE,
        actor=actor,
        rationale=rationale,
        content_hash=digest,
        parent_id=approval.id,
        event_id=event.id,
        summary=summary,
    )
    session.add(row)
    session.flush()
    return row


def current_release(session: Session, settings: Settings, run: Run) -> SignOff | None:
    """The active release, if it still covers the run as it is now."""
    if blockers(session, run):
        return None
    maker = _active(session, run.id, SignOffStage.MAKER)
    checker = _approval(session, settings, run.id, maker, content_hash(session, run.id))
    return _released(session, run.id, checker)


def status(session: Session, settings: Settings, run: Run) -> dict[str, Any]:
    digest = content_hash(session, run.id)
    maker = _active(session, run.id, SignOffStage.MAKER)
    checker = _approval(session, settings, run.id, maker, digest)
    released = _released(session, run.id, checker)
    history = list(
        session.scalars(
            select(SignOff).where(SignOff.run_id == run.id).order_by(SignOff.created_at)
        )
    )
    reasons = blockers(session, run)
    approval_valid = checker is not None and not reasons
    release_blockers = list(reasons)
    if not approval_valid:
        release_blockers.append("release is blocked until an authorised checker approves")
    policies = policy_summary(session, run.id)
    return {
        "run_id": str(run.id),
        "content_hash": digest,
        "maker": maker,
        "checker": checker,
        "release": released if approval_valid else None,
        "history": history,
        "submit_blockers": reasons,
        "release_blockers": release_blockers,
        "can_submit": not reasons,
        "can_release": not release_blockers,
        "approval_valid": approval_valid,
        "authorized_approvers_configured": bool(settings.authorized_approvers),
        "policies": policies,
        "pending_policies": [p["rule_id"] for p in policies if p["pending"]],
        "failed_policies": [p["rule_id"] for p in policies if p["failed"]],
    }
