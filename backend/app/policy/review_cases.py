"""Persistence helpers for durable, historical review cases.

These helpers are not an authentication or authorization boundary. No API route exposes them;
any future human write integration must authenticate and authorize the actor before calling.
"""

from __future__ import annotations

from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.models import (
    ReviewAction,
    ReviewCase,
    ReviewCaseStatus,
    ReviewDisposition,
    ReviewEvent,
    utcnow,
)
from app.policy.canonical import seal_digest
from app.policy.review_contracts import (
    FactReviewTarget,
    FindingReviewTarget,
    PolicyEvaluationReviewTarget,
    ReviewCaseAnchor,
    load_review_anchor,
)
from app.schemas import ReviewCaseEventAppend


class ReviewCaseNotFound(LookupError):
    """No durable review case has the requested ID."""


class ReviewCaseAnchorMismatch(ValueError):
    """Stored anchor metadata is inconsistent with its sealed packet."""


class StaleReviewCaseRevision(RuntimeError):
    """The case changed after the caller read its expected revision."""


def _validated_anchor(payload: str, digest: str) -> ReviewCaseAnchor:
    anchor = load_review_anchor(payload, digest)
    if anchor.canonical_bytes().decode("utf-8") != payload:
        raise ValueError("review anchor payload must use canonical serialization")
    return anchor


def _target_fields(anchor: ReviewCaseAnchor) -> dict[str, object]:
    target = anchor.target
    values: dict[str, object] = {
        "target_kind": target.kind,
        "target_key": seal_digest("auris.review-case-target.v1", target.model_dump(mode="python")),
        "run_id": target.run_id,
        "generation_id": target.generation.record_id,
        "generation_sha256": target.generation.sha256,
        "finding_id": None,
        "fact_id": None,
        "policy_batch_id": None,
    }
    if isinstance(target, FindingReviewTarget):
        values["finding_id"] = target.finding_id
    elif isinstance(target, FactReviewTarget):
        values["fact_id"] = target.fact_id
    elif isinstance(target, PolicyEvaluationReviewTarget):
        values["policy_batch_id"] = target.policy_batch_id
    else:  # pragma: no cover - the discriminated contract limits target variants.
        raise ValueError("unsupported review target")
    return values


def _verify_case_anchor(case: ReviewCase) -> ReviewCaseAnchor:
    anchor = _validated_anchor(case.anchor_payload, case.anchor_sha256)
    expected = _target_fields(anchor)
    actual = {
        key: getattr(case, key)
        for key in (
            "target_kind",
            "target_key",
            "run_id",
            "generation_id",
            "generation_sha256",
            "finding_id",
            "fact_id",
            "policy_batch_id",
        )
    }
    if actual != expected or case.anchor_schema_version != anchor.schema_version:
        raise ReviewCaseAnchorMismatch("review case columns do not match its sealed anchor")
    return anchor


def create_review_case(session: Session, anchor_payload: str, anchor_sha256: str) -> ReviewCase:
    """Insert or return the unique case for this run and exact target fingerprint.

    The caller owns the transaction. This operation does not expose a human-review endpoint.
    """
    anchor = _validated_anchor(anchor_payload, anchor_sha256)
    target_values = _target_fields(anchor)
    values = {
        "id": uuid4(),
        **target_values,
        "anchor_schema_version": anchor.schema_version,
        "anchor_payload": anchor_payload,
        "anchor_sha256": anchor_sha256,
        "status": ReviewCaseStatus.OPEN,
        "disposition": ReviewDisposition.PENDING,
        "revision": 0,
        "created_at": utcnow(),
        "updated_at": utcnow(),
    }
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        session.execute(
            sqlite_insert(ReviewCase)
            .values(**values)
            .on_conflict_do_nothing(index_elements=[ReviewCase.run_id, ReviewCase.target_key])
        )
    elif dialect == "postgresql":
        session.execute(
            pg_insert(ReviewCase)
            .values(**values)
            .on_conflict_do_nothing(index_elements=[ReviewCase.run_id, ReviewCase.target_key])
        )
    else:
        raise ValueError(f"unsupported review-case persistence dialect: {dialect}")
    case = session.scalars(
        select(ReviewCase)
        .where(
            ReviewCase.run_id == target_values["run_id"],
            ReviewCase.target_key == target_values["target_key"],
        )
        .execution_options(populate_existing=True)
    ).one()
    _verify_case_anchor(case)
    if (case.anchor_payload, case.anchor_sha256) != (anchor_payload, anchor_sha256):
        raise ReviewCaseAnchorMismatch("same review target already has a different anchor")
    return case


def get_review_case(session: Session, case_id: UUID) -> ReviewCase:
    """Retrieve a case and revalidate its stored anchor and denormalized identity columns."""
    case = session.scalars(
        select(ReviewCase).where(ReviewCase.id == case_id).execution_options(populate_existing=True)
    ).one_or_none()
    if case is None:
        raise ReviewCaseNotFound(str(case_id))
    _verify_case_anchor(case)
    return case


def append_review_case_event(
    session: Session,
    case_id: UUID,
    event_data: ReviewCaseEventAppend,
) -> tuple[ReviewCase, ReviewEvent]:
    """Atomically advance the case projection and append one immutable event.

    ``actor_ref`` is stored as supplied and is not authenticated here. This internal helper must
    only be called after a future trusted identity/authorization boundary has approved the actor.
    No fact, exception, or machine policy-result rows are changed by this operation.
    """
    case = get_review_case(session, case_id)
    if event_data.expected_revision != case.revision:
        raise StaleReviewCaseRevision("review case revision is stale")
    if event_data.action == ReviewAction.COMMENT and (
        event_data.status != case.status or event_data.disposition != case.disposition
    ):
        raise ValueError("comment events cannot change case status or disposition")

    next_revision = case.revision + 1
    now = utcnow()
    before = {
        "status": case.status.value,
        "disposition": case.disposition.value,
        "revision": case.revision,
    }
    after = {
        "status": event_data.status.value,
        "disposition": event_data.disposition.value,
        "revision": next_revision,
    }
    event_id = uuid4()
    # A savepoint keeps the projection and event atomic even when a caller catches an insert error.
    with session.begin_nested():
        result = cast(
            CursorResult[Any],
            session.execute(
                update(ReviewCase)
                .where(
                    ReviewCase.id == case_id,
                    ReviewCase.revision == event_data.expected_revision,
                )
                .values(
                    status=event_data.status,
                    disposition=event_data.disposition,
                    revision=next_revision,
                    updated_at=now,
                )
            ),
        )
        if result.rowcount != 1:
            raise StaleReviewCaseRevision("review case revision is stale")
        event_row = ReviewEvent(
            id=event_id,
            run_id=case.run_id,
            exception_id=None,
            review_case_id=case.id,
            case_revision=next_revision,
            actor_ref=event_data.actor_ref,
            actor=event_data.actor_ref,
            action=event_data.action,
            target_type="review_case",
            target_id=str(case.id),
            before=before,
            after=after,
            rationale=event_data.rationale,
            created_at=now,
        )
        session.add(event_row)
        session.flush()

    updated = get_review_case(session, case_id)
    persisted_event = session.get(ReviewEvent, event_id)
    if persisted_event is None:  # pragma: no cover - flush above persisted this event.
        raise RuntimeError("review event disappeared after being flushed")
    return updated, persisted_event
