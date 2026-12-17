"""Reviewer decisions on facts, exceptions and policy rules. Every one needs a rationale.

* A **correction** or **confirmation** never edits the stored fact. It adds a canonical row
  that supersedes it (`supersedes_id`), re-verifies that row against its evidence, and records
  a review event holding the original and the new value, the actor, the time and the reason.
* A **waiver** closes a non-blocking exception with a reason. Blocking exceptions can only be
  cleared by fixing the fact; uncertain policy outcomes only by a determination.
* Every change propagates (app.review.propagation) and invalidates an existing sign-off.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.extraction.catalog import get_spec
from app.models import (
    ChangePropagation,
    Evidence,
    ExceptionKind,
    ExceptionStatus,
    ExtractedField,
    ExtractionMethod,
    FieldRole,
    PolicyOutcome,
    PolicyTest,
    ReviewAction,
    ReviewEvent,
    ReviewException,
    Run,
    Severity,
    utcnow,
)
from app.review.facts import (
    ReviewValueError,
    Verification,
    active_canonical,
    matches_exception,
    parse_value,
    snapshot,
    superseded_ids,
    verify_fact,
)
from app.review.policy import record_determination
from app.review.propagation import invalidate_sign_offs, propagate_change, refresh_sections


class ReviewConflict(RuntimeError):
    """The request does not fit the current state (HTTP 409)."""


class ReviewInvalid(ValueError):
    """The request itself is wrong (HTTP 422)."""


def require_rationale(rationale: str) -> str:
    text = (rationale or "").strip()
    if len(text) < 3:
        raise ReviewInvalid("a rationale is required for every review decision")
    return text


def require_actor(actor: str) -> str:
    text = (actor or "").strip()
    if not text:
        raise ReviewInvalid("an actor is required for every review decision")
    return text


@dataclass
class CorrectionOutcome:
    field: ExtractedField
    original: ExtractedField | None
    event: ReviewEvent
    verification: Verification
    exception: ReviewException | None
    propagation: ChangePropagation


def _open_exception(
    session: Session, run: Run, exception_id: uuid.UUID | None
) -> ReviewException | None:
    if exception_id is None:
        return None
    exception = session.get(ReviewException, exception_id)
    if exception is None or exception.run_id != run.id:
        raise LookupError("exception not found in this run")
    if exception.status != ExceptionStatus.OPEN:
        raise ReviewConflict(f"the exception is already {exception.status.value}")
    return exception


def _current(session: Session, run: Run, field_id: uuid.UUID) -> ExtractedField:
    row = session.get(ExtractedField, field_id)
    if row is None or row.run_id != run.id:
        raise LookupError("field not found in this run")
    if row.role != FieldRole.CANONICAL:
        raise ReviewInvalid("only a canonical fact can be corrected; pick a reading instead")
    replaced = session.scalar(
        superseded_ids(run.id).where(ExtractedField.supersedes_id == row.id).limit(1)
    )
    if replaced is not None:
        raise ReviewConflict("this fact was already replaced; correct the current one")
    return row


def apply_fact_decision(
    session: Session,
    run: Run,
    *,
    action: ReviewAction,
    actor: str,
    rationale: str,
    field_id: uuid.UUID | None = None,
    field_key: str | None = None,
    value: str | None = None,
    unit: str | None = None,
    candidate_id: uuid.UUID | None = None,
    evidence_id: str | None = None,
    period: str | None = None,
    entity: str | None = None,
    exception_id: uuid.UUID | None = None,
) -> CorrectionOutcome:
    """Confirm a fact as it stands, or correct it, as a new superseding canonical row."""
    actor, rationale = require_actor(actor), require_rationale(rationale)
    if action not in {ReviewAction.CORRECT, ReviewAction.CONFIRM}:
        raise ReviewInvalid("action must be correct or confirm")
    exception = _open_exception(session, run, exception_id)
    original = _current(session, run, field_id) if field_id else None
    key = original.field_key if original else (field_key or (exception and exception.field_key))
    if not key:
        raise ReviewInvalid("name the fact: field_id, or field_key for a missing fact")
    if field_key and key != field_key:
        raise ReviewInvalid("the requested field does not match the correction target")
    if exception:
        if exception.kind == ExceptionKind.POLICY_UNCERTAIN or exception.field_key != key:
            raise ReviewInvalid("the decision must address this exception's field")
        if original and not matches_exception(original, exception):
            raise ReviewInvalid("the selected fact does not belong to this exception")
        if not original and exception.candidate_ids and not candidate_id:
            raise ReviewInvalid("select the current fact or a cited reading for this exception")
    try:
        spec = get_spec(key)
    except KeyError as exc:
        raise ReviewInvalid(f"{key} is not in the field catalogue") from exc

    row = ExtractedField(
        id=uuid.uuid4(),
        run_id=run.id,
        field_key=key,
        role=FieldRole.CANONICAL,
        supersedes_id=original.id if original else None,
        extractor="reviewer",
    )
    base = original
    if action == ReviewAction.CONFIRM:
        if original is None:
            raise ReviewInvalid("confirm needs the fact to confirm (field_id)")
        if value is not None or candidate_id is not None:
            raise ReviewInvalid("confirm keeps the value; use correct to change it")
    elif candidate_id is not None:
        candidate = session.get(ExtractedField, candidate_id)
        if (
            candidate is None
            or candidate.run_id != run.id
            or candidate.role != FieldRole.CANDIDATE
            or candidate.field_key != key
        ):
            raise ReviewInvalid("the chosen reading is not a candidate for this fact in this run")
        if exception and not matches_exception(candidate, exception):
            raise ReviewInvalid("the chosen reading is unrelated to this exception")
        if original and (
            candidate.period != original.period
            or candidate.entity != original.entity
            or candidate.accounting_basis != original.accounting_basis
            or (spec.per_document and candidate.document_id != original.document_id)
        ):
            raise ReviewInvalid("the reading must match this fact's period, entity and basis")
        if value is not None or (evidence_id and evidence_id != candidate.evidence_id):
            raise ReviewInvalid("use the selected reading's own value and source")
        base = candidate
        row.selected_candidate_id = candidate.id
    elif value is None:
        raise ReviewInvalid("correct needs a value, or a candidate reading to adopt")

    if base is not None:
        for column in (
            "document_id",
            "raw_value",
            "value_text",
            "value_decimal",
            "value_decimal_exact",
            "original_unit",
            "normalized_unit",
            "period",
            "accounting_basis",
            "evidence_id",
            "method",
            "confidence",
            "entity",
            "period_start",
            "period_end",
            "period_months",
            "original_value",
            "original_value_exact",
            "value_date",
            "page_number",
            "source_priority",
        ):
            setattr(row, column, getattr(base, column))
        if row.selected_candidate_id is None and original is not None:
            row.selected_candidate_id = original.selected_candidate_id

    if action == ReviewAction.CORRECT and candidate_id is None:
        try:
            parsed = parse_value(spec, value or "", unit)
        except ReviewValueError as exc:
            raise ReviewInvalid(str(exc)) from exc
        row.raw_value = parsed.raw
        row.value_text = parsed.value_text
        row.value_decimal = parsed.value_decimal
        row.value_decimal_exact = (
            str(parsed.value_decimal) if parsed.value_decimal is not None else None
        )
        row.original_value = parsed.original_value
        row.original_value_exact = (
            str(parsed.original_value) if parsed.original_value is not None else None
        )
        row.original_unit = parsed.original_unit
        row.normalized_unit = parsed.normalized_unit
        row.value_date = parsed.value_date
        row.method = ExtractionMethod.MANUAL
        row.confidence = None
    if row.method is None:
        row.method = ExtractionMethod.MANUAL
    if base and (
        (period is not None and period != base.period)
        or (entity is not None and entity != base.entity)
    ):
        raise ReviewInvalid("the period and entity cannot be changed on an existing reading")
    if period is not None:
        row.period = period or None
    if entity is not None:
        row.entity = entity or None
    if exception and not original:
        details = exception.details or {}
        if details.get("period") and row.period != details["period"]:
            raise ReviewInvalid("supply the period named in the exception")
        if details.get("entity") and row.entity != details["entity"]:
            raise ReviewInvalid("supply the entity named in the exception")
    if evidence_id is not None:
        evidence = session.get(Evidence, evidence_id)
        if evidence is None:
            raise ReviewInvalid(f"evidence {evidence_id} does not exist")
        if str(evidence.document_id) not in {str(d) for d in run.document_ids}:
            raise ReviewInvalid("the chosen evidence is outside this run")
        if original and spec.per_document and evidence.document_id != original.document_id:
            raise ReviewInvalid("this fact belongs to a different document")
        row.evidence_id = evidence.id
        row.document_id = evidence.document_id
        row.page_number = evidence.page_number
    if row.raw_value is None:
        row.raw_value = ""

    if original is None and not spec.multi:
        existing = select(ExtractedField.id).where(
            active_canonical(run.id),
            ExtractedField.field_key == key,
            ExtractedField.period == row.period,
            ExtractedField.entity == row.entity,
        )
        if spec.per_document:
            existing = existing.where(ExtractedField.document_id == row.document_id)
        if session.scalar(existing.limit(1)) is not None:
            raise ReviewConflict("a current fact already exists for this scope; use its field_id")
    verification = verify_fact(session, run, row)
    row.validation_status = verification.status

    event = ReviewEvent(
        id=uuid.uuid4(),
        run_id=run.id,
        exception_id=exception.id if exception else None,
        actor=actor,
        action=action,
        target_type="extracted_field",
        target_id=str(original.id) if original else key,
        before=snapshot(original),
        after={**(snapshot(row) or {}), "verification": verification.as_dict()},
        rationale=rationale,
    )
    row.details = {
        "review": {
            "action": action.value,
            "actor": actor,
            "rationale": rationale,
            "event_id": str(event.id),
            "at": utcnow().isoformat(),
            "original_field_id": str(original.id) if original else None,
            "exception_id": str(exception.id) if exception else None,
        },
        "verification": verification.as_dict(),
    }
    session.add(event)
    session.flush()  # the event must exist before the row and the propagation refer to it
    session.add(row)
    session.flush()

    if exception is not None and verification.passed:
        exception.status = ExceptionStatus.RESOLVED
        exception.resolved_at = utcnow()

    propagation = propagate_change(
        session,
        run.id,
        [key],
        trigger_event_id=event.id,
        reason=f"{action.value} of {key} by {actor}",
    )
    return CorrectionOutcome(row, original, event, verification, exception, propagation)


def waive_exception(
    session: Session, run: Run, exception_id: uuid.UUID, actor: str, rationale: str
) -> tuple[ReviewException, ReviewEvent]:
    actor, rationale = require_actor(actor), require_rationale(rationale)
    exception = _open_exception(session, run, exception_id)
    assert exception is not None
    if exception.severity == Severity.BLOCKING:
        raise ReviewConflict("a blocking exception cannot be waived: correct or confirm the fact")
    # Waiving a policy_uncertain exception *defers* the rule: its outcome stays manual review
    # (pending), visible in the sign-off status and the release record. It never passes.
    before = {"status": exception.status.value}
    exception.status = ExceptionStatus.WAIVED
    exception.resolved_at = utcnow()
    event = ReviewEvent(
        run_id=run.id,
        exception_id=exception.id,
        actor=actor,
        action=ReviewAction.WAIVE,
        target_type="exception",
        target_id=str(exception.id),
        before=before,
        after={"status": exception.status.value},
        rationale=rationale,
    )
    session.add(event)
    session.flush()
    invalidate_sign_offs(session, run.id, f"exception waived by {actor}")
    refresh_sections(session, run.id)
    return exception, event


def comment_exception(
    session: Session, run: Run, exception_id: uuid.UUID, actor: str, rationale: str
) -> ReviewEvent:
    actor, rationale = require_actor(actor), require_rationale(rationale)
    exception = session.get(ReviewException, exception_id)
    if exception is None or exception.run_id != run.id:
        raise LookupError("exception not found in this run")
    event = ReviewEvent(
        run_id=run.id,
        exception_id=exception.id,
        actor=actor,
        action=ReviewAction.COMMENT,
        target_type="exception",
        target_id=str(exception.id),
        before=None,
        after=None,
        rationale=rationale,
    )
    session.add(event)
    session.flush()
    return event


def determine_policy(
    session: Session,
    run: Run,
    rule_id: str,
    outcome: PolicyOutcome,
    actor: str,
    rationale: str,
) -> tuple[PolicyTest, ReviewEvent, ChangePropagation]:
    actor, rationale = require_actor(actor), require_rationale(rationale)
    if outcome == PolicyOutcome.MANUAL_REVIEW:
        raise ReviewInvalid("a determination must be pass, fail or conditional")
    try:
        determination = record_determination(session, run.id, rule_id, outcome, actor, rationale)
    except LookupError:
        raise
    engine = session.get(PolicyTest, determination.supersedes_id)
    event = ReviewEvent(
        run_id=run.id,
        actor=actor,
        action=ReviewAction.DETERMINE,
        target_type="policy_test",
        target_id=str(determination.id),
        before={
            "rule_id": rule_id,
            "policy_test_id": str(engine.id) if engine else None,
            "outcome": engine.outcome.value if engine else None,
        },
        after={
            "rule_id": rule_id,
            "policy_test_id": str(determination.id),
            "outcome": outcome.value,
        },
        rationale=rationale,
    )
    session.add(event)
    session.flush()
    sections = refresh_sections(session, run.id)
    invalidated = invalidate_sign_offs(session, run.id, f"{rule_id} determined by {actor}")
    record = ChangePropagation(
        run_id=run.id,
        trigger_event_id=event.id,
        changed_fields=[],
        effects={
            "reason": f"{rule_id} determined {outcome.value} by {actor}",
            "metrics": {"affected": [], "changed": []},
            "policies": {"affected": [rule_id], "changed": [rule_id]},
            "sections": {"affected": [], "changed": sections["recomputed"]},
            "sign_offs_invalidated": invalidated,
        },
    )
    session.add(record)
    session.flush()
    return determination, event, record


def describe(outcome: CorrectionOutcome) -> dict[str, Any]:
    return {
        "field_id": str(outcome.field.id),
        "original_field_id": str(outcome.original.id) if outcome.original else None,
        "event_id": str(outcome.event.id),
        "verification": outcome.verification.as_dict(),
        "exception_status": outcome.exception.status.value if outcome.exception else None,
        "propagation_id": str(outcome.propagation.id),
    }
