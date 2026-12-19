"""Analyst review: exception queue, evidence comparison, audited decisions, lineage, sign-off.

All decisions need an actor and a rationale, write an append-only review event, and propagate.
The session owns the actor. A conflicting identity from another tab is rejected.
"""

from __future__ import annotations

import hashlib
import uuid
from collections import Counter, defaultdict
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import DbSession, ServicesDep, actor_for
from app.audit_chain import verify_run
from app.models import (
    ChangePropagation,
    Evidence,
    ExceptionStatus,
    ExtractedField,
    FieldRole,
    PolicyTest,
    ReportSection,
    ReviewEvent,
    ReviewException,
    Run,
    Severity,
)
from app.review import signoff
from app.review.corrections import (
    ReviewConflict,
    ReviewInvalid,
    apply_fact_decision,
    comment_exception,
    determine_policy,
    waive_exception,
)
from app.review.facts import active_canonical, chain_of, matches_exception
from app.review.gates import gate_category, open_gates, summarize
from app.review.lineage import RULES, build_lineage, focus
from app.schemas import (
    AuditChainRead,
    ChangePropagationRead,
    ComparisonRead,
    Decision,
    DecisionResult,
    EvidenceRead,
    ExceptionRead,
    ExtractedFieldRead,
    FactDecision,
    FactHistory,
    GateItem,
    LineageRead,
    PolicyDetermination,
    PolicyTestRead,
    QueueItem,
    ReportSectionRead,
    ReviewEventRead,
    ReviewQueueRead,
    SignOffDecision,
    SignOffRead,
    SignOffStatusRead,
)

router = APIRouter(prefix="/api/runs/{run_id}", tags=["review"])

_SEVERITY_ORDER = {s: i for i, s in enumerate(Severity)}
_STATUS_ORDER = {ExceptionStatus.OPEN: 0, ExceptionStatus.RESOLVED: 1, ExceptionStatus.WAIVED: 2}


def _run(db: Session, run_id: uuid.UUID, *, lock: bool = False) -> Run:
    # Serialize decisions on the same submission before reading facts or sign-offs.
    if lock and db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    run = db.get(Run, run_id, with_for_update=lock)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


def _decide(db: Session, action: Any) -> Any:
    """Run one decision in a transaction and map review errors to HTTP statuses."""
    try:
        result = action()
        db.commit()
        return result
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReviewInvalid as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ReviewConflict as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except signoff.NotAuthorized as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _events_for(db: Session, run_id: uuid.UUID) -> list[ReviewEvent]:
    return list(
        db.scalars(
            select(ReviewEvent)
            .where(ReviewEvent.run_id == run_id)
            .order_by(ReviewEvent.created_at, ReviewEvent.id)
        )
    )


# --------------------------------------------------------------------------- queue


@router.get("/review/queue", response_model=ReviewQueueRead)
def review_queue(
    run_id: uuid.UUID,
    db: DbSession,
    status: ExceptionStatus | None = None,
    severity: Severity | None = None,
    gate: str | None = None,
) -> ReviewQueueRead:
    """The analyst exception queue: what interrupts the run first, then by severity."""
    run = _run(db, run_id)
    rows = list(db.scalars(select(ReviewException).where(ReviewException.run_id == run_id)))
    events = _events_for(db, run_id)
    by_exception: dict[uuid.UUID, list[ReviewEvent]] = {}
    for event in events:
        if event.exception_id:
            by_exception.setdefault(event.exception_id, []).append(event)
    current: dict[str, list[ExtractedField]] = defaultdict(list)
    for fact in db.scalars(select(ExtractedField).where(active_canonical(run_id))):
        current[fact.field_key].append(fact)
    items = []
    for row in rows:
        category = gate_category(row)
        if status and row.status != status:
            continue
        if severity and row.severity != severity:
            continue
        if gate and category != gate:
            continue
        matches = [f.id for f in current.get(row.field_key or "", []) if matches_exception(f, row)]
        items.append(
            QueueItem(
                exception=ExceptionRead.model_validate(row),
                gate=category,
                current_field_id=matches[0] if len(matches) == 1 else None,
                events=[ReviewEventRead.model_validate(e) for e in by_exception.get(row.id, [])],
            )
        )
    items.sort(
        key=lambda i: (
            _STATUS_ORDER[i.exception.status],
            i.gate is None,
            _SEVERITY_ORDER[i.exception.severity],
            i.exception.kind.value,
            i.exception.title,
        )
    )
    gates = open_gates(db, run_id)
    return ReviewQueueRead(
        run_id=run_id,
        run_status=run.status,
        gates=[GateItem(**g) for g in gates],
        counts={
            "status": dict(Counter(r.status.value for r in rows)),
            "severity": dict(
                Counter(r.severity.value for r in rows if r.status == ExceptionStatus.OPEN)
            ),
            "gate": summarize(gates),
        },
        items=items,
    )


@router.get("/review/evidence", response_model=list[EvidenceRead])
def search_evidence(
    run_id: uuid.UUID, db: DbSession, q: str = Query(min_length=1, max_length=160)
) -> list[Evidence]:
    """Find regions for a missing fact without admitting sources outside the run."""
    run = _run(db, run_id)
    if not q.strip():
        return []
    return list(
        db.scalars(
            select(Evidence)
            .where(
                Evidence.document_id.in_([uuid.UUID(str(i)) for i in run.document_ids]),
                Evidence.text.icontains(q.strip(), autoescape=True),
            )
            .order_by(Evidence.document_id, Evidence.page_number, Evidence.id)
            .limit(25)
        )
    )


@router.get("/review/exceptions/{exception_id}", response_model=ComparisonRead)
def compare(run_id: uuid.UUID, exception_id: uuid.UUID, db: DbSession) -> ComparisonRead:
    """Evidence comparison for one exception: current fact, history, every reading, sources."""
    run = _run(db, run_id)
    exception = db.get(ReviewException, exception_id)
    if exception is None or exception.run_id != run_id:
        raise HTTPException(status_code=404, detail="exception not found")
    key = exception.field_key
    current: list[ExtractedField] = []
    history: list[ExtractedField] = []
    candidates: list[ExtractedField] = []
    if key:
        current = list(
            db.scalars(
                select(ExtractedField).where(
                    active_canonical(run_id), ExtractedField.field_key == key
                )
            )
        )
        history = list(
            db.scalars(
                select(ExtractedField)
                .where(
                    ExtractedField.run_id == run_id,
                    ExtractedField.role == FieldRole.CANONICAL,
                    ExtractedField.field_key == key,
                )
                .order_by(ExtractedField.created_at)
            )
        )
        candidates = list(
            db.scalars(
                select(ExtractedField)
                .where(
                    ExtractedField.run_id == run_id,
                    ExtractedField.role == FieldRole.CANDIDATE,
                    ExtractedField.field_key == key,
                )
                .order_by(ExtractedField.source_priority, ExtractedField.page_number)
            )
        )
    current = [row for row in current if matches_exception(row, exception)]
    candidates = [row for row in candidates if matches_exception(row, exception)]
    history = [row for row in history if matches_exception(row, exception)]
    evidence_ids = set(exception.evidence_ids or []) | {
        row.evidence_id for row in [*current, *history, *candidates] if row.evidence_id
    }
    evidence = (
        list(
            db.scalars(
                select(Evidence).where(
                    Evidence.id.in_(evidence_ids),
                    Evidence.document_id.in_([uuid.UUID(str(i)) for i in run.document_ids]),
                )
            )
        )
        if evidence_ids
        else []
    )
    field_ids = {str(row.id) for row in history} | {key or ""}
    events = [
        e
        for e in _events_for(db, run_id)
        if e.exception_id == exception.id or e.target_id in field_ids
    ]
    policy_test = None
    policy_id = (exception.details or {}).get("policy_test_id")
    if policy_id and _is_uuid(policy_id):
        policy_test = db.scalar(
            select(PolicyTest).where(
                PolicyTest.id == uuid.UUID(str(policy_id)), PolicyTest.run_id == run_id
            )
        )
    return ComparisonRead(
        exception=ExceptionRead.model_validate(exception),
        current=[ExtractedFieldRead.model_validate(r) for r in current],
        history=[ExtractedFieldRead.model_validate(r) for r in history],
        candidates=[ExtractedFieldRead.model_validate(r) for r in candidates],
        evidence=[EvidenceRead.model_validate(e) for e in evidence],
        events=[ReviewEventRead.model_validate(e) for e in events],
        policy_test=PolicyTestRead.model_validate(policy_test) if policy_test else None,
    )


def _is_uuid(value: object) -> bool:
    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True


# --------------------------------------------------------------------------- decisions


@router.post("/review/facts", response_model=DecisionResult, status_code=201)
def decide_fact(run_id: uuid.UUID, body: FactDecision, db: DbSession) -> DecisionResult:
    """Confirm or correct a fact. Re-verifies it and propagates the change downstream."""
    run = _run(db, run_id, lock=True)
    if db.info.get("exercise"):
        candidate = db.get(ExtractedField, body.candidate_id) if body.candidate_id else None
        if (
            body.action != "correct"
            or not body.exception_id
            or not body.field_id
            or not candidate
            or candidate.field_key != "anchor.allocation_price"
            or candidate.value_decimal != 105
        ):
            raise HTTPException(422, "Adopt the price cited in the anchor allocation letter.")
    outcome = _decide(
        db,
        lambda: apply_fact_decision(
            db,
            run,
            action=body.action,
            actor=actor_for(db, body.actor),
            rationale=body.rationale,
            field_id=body.field_id,
            field_key=body.field_key,
            value=body.value,
            unit=body.unit,
            candidate_id=body.candidate_id,
            evidence_id=body.evidence_id,
            period=body.period,
            entity=body.entity,
            exception_id=body.exception_id,
        ),
    )
    return DecisionResult(
        event=ReviewEventRead.model_validate(outcome.event),
        field=ExtractedFieldRead.model_validate(outcome.field),
        original=ExtractedFieldRead.model_validate(outcome.original) if outcome.original else None,
        verification=outcome.verification.as_dict(),
        exception=ExceptionRead.model_validate(outcome.exception) if outcome.exception else None,
        propagation=ChangePropagationRead.model_validate(outcome.propagation),
    )


@router.post("/review/exceptions/{exception_id}/waive", response_model=DecisionResult)
def waive(
    run_id: uuid.UUID, exception_id: uuid.UUID, body: Decision, db: DbSession
) -> DecisionResult:
    """Close a non-blocking exception with a reason (defers an uncertain policy rule)."""
    run = _run(db, run_id, lock=True)
    exception, event = _decide(
        db,
        lambda: waive_exception(db, run, exception_id, actor_for(db, body.actor), body.rationale),
    )
    return DecisionResult(
        event=ReviewEventRead.model_validate(event),
        exception=ExceptionRead.model_validate(exception),
    )


@router.post("/review/exceptions/{exception_id}/comment", response_model=DecisionResult)
def comment(
    run_id: uuid.UUID, exception_id: uuid.UUID, body: Decision, db: DbSession
) -> DecisionResult:
    run = _run(db, run_id, lock=True)
    event = _decide(
        db,
        lambda: comment_exception(db, run, exception_id, actor_for(db, body.actor), body.rationale),
    )
    return DecisionResult(event=ReviewEventRead.model_validate(event))


@router.post("/review/policies/{rule_id}", response_model=DecisionResult)
def determine(
    run_id: uuid.UUID, rule_id: str, body: PolicyDetermination, db: DbSession
) -> DecisionResult:
    """Record a person's outcome for a rule. The engine's evaluation is kept beside it."""
    run = _run(db, run_id, lock=True)
    if db.info.get("exercise") and rule_id != "R01":
        raise HTTPException(403, "This exercise covers the outstanding rating check only.")
    if rule_id not in RULES:
        raise HTTPException(status_code=404, detail=f"unknown rule {rule_id}")
    test, event, propagation = _decide(
        db,
        lambda: determine_policy(
            db, run, rule_id, body.outcome, actor_for(db, body.actor), body.rationale
        ),
    )
    return DecisionResult(
        event=ReviewEventRead.model_validate(event),
        policy_test=PolicyTestRead.model_validate(test),
        propagation=ChangePropagationRead.model_validate(propagation),
    )


@router.get("/review/facts/{field_id}/history", response_model=FactHistory)
def fact_history(run_id: uuid.UUID, field_id: uuid.UUID, db: DbSession) -> FactHistory:
    _run(db, run_id)
    row = db.get(ExtractedField, field_id)
    if row is None or row.run_id != run_id:
        raise HTTPException(status_code=404, detail="field not found")
    chain = chain_of(db, row)
    ids = {str(r.id) for r in chain} | {row.field_key}
    return FactHistory(
        chain=[ExtractedFieldRead.model_validate(r) for r in chain],
        events=[
            ReviewEventRead.model_validate(e) for e in _events_for(db, run_id) if e.target_id in ids
        ],
    )


@router.get("/review/audit-chain", response_model=AuditChainRead)
def audit_chain(run_id: uuid.UUID, db: DbSession) -> dict[str, Any]:
    """Recompute the run's event hashes: any change made outside the app breaks the chain."""
    _run(db, run_id)
    return verify_run(db, run_id).as_dict()


@router.get("/review/events", response_model=list[ReviewEventRead])
def review_events(run_id: uuid.UUID, db: DbSession) -> list[ReviewEvent]:
    _run(db, run_id)
    return _events_for(db, run_id)


@router.get("/review/propagations", response_model=list[ChangePropagationRead])
def propagations(run_id: uuid.UUID, db: DbSession) -> list[ChangePropagation]:
    _run(db, run_id)
    return list(
        db.scalars(
            select(ChangePropagation)
            .where(ChangePropagation.run_id == run_id)
            .order_by(ChangePropagation.created_at)
        )
    )


@router.get("/policy-tests", response_model=list[PolicyTestRead])
def policy_tests(run_id: uuid.UUID, db: DbSession, include_stale: bool = False) -> list[PolicyTest]:
    _run(db, run_id)
    query = select(PolicyTest).where(PolicyTest.run_id == run_id)
    if not include_stale:
        query = query.where(PolicyTest.freshness_status == "fresh")
    return list(db.scalars(query.order_by(PolicyTest.rule_id, PolicyTest.evaluated_at)))


# --------------------------------------------------------------------------- lineage


@router.get("/lineage", response_model=LineageRead)
def lineage(
    run_id: uuid.UUID,
    db: DbSession,
    node: str | None = Query(
        default=None,
        description="Focus on one node (e.g. metric:<id>, field:<id>, section:<name>): "
        "everything upstream and downstream of it.",
    ),
) -> LineageRead:
    """source → field → formula → metric → policy test → report section."""
    _run(db, run_id)
    graph = build_lineage(db, run_id)
    if node:
        graph = focus(graph, node)
    return LineageRead(run_id=run_id, focus=node, nodes=graph["nodes"], edges=graph["edges"])


@router.get("/report-sections", response_model=list[ReportSectionRead])
def report_sections(run_id: uuid.UUID, db: DbSession) -> list[ReportSection]:
    _run(db, run_id)
    return list(
        db.scalars(
            select(ReportSection)
            .where(ReportSection.run_id == run_id)
            .order_by(ReportSection.section_key)
        )
    )


# --------------------------------------------------------------------------- sign-off


def _status(db: Session, services: ServicesDep, run: Run) -> SignOffStatusRead:
    data = signoff.status(db, services.settings, run)
    # A replacement submission can have identical content but a different maker or rationale.
    chain = [data["content_hash"], *sorted(f"{r.id}:{r.status}" for r in data["history"])]
    data["decision_version"] = hashlib.sha256("|".join(chain).encode()).hexdigest()
    if services.settings.evaluation_only:
        data["can_release"] = False
        data["release_blockers"].append("Exercises cannot release a package.")
        if services.settings.authorized_approvers:
            data["can_submit"] = False
    return SignOffStatusRead.model_validate(
        {
            **data,
            "maker": SignOffRead.model_validate(data["maker"]) if data["maker"] else None,
            "checker": SignOffRead.model_validate(data["checker"]) if data["checker"] else None,
            "release": SignOffRead.model_validate(data["release"]) if data["release"] else None,
            "history": [SignOffRead.model_validate(r) for r in data["history"]],
        }
    )


@router.get("/signoff", response_model=SignOffStatusRead)
def signoff_status(run_id: uuid.UUID, db: DbSession, services: ServicesDep) -> SignOffStatusRead:
    return _status(db, services, _run(db, run_id))


def _locked_submission(
    db: Session, services: ServicesDep, run_id: uuid.UUID, body: SignOffDecision
) -> Run:
    actor_for(db, body.actor)
    run = _run(db, run_id, lock=True)
    if not db.info.get("fixture") or body.expected_version is not None:
        current = _status(db, services, run)
        if current.decision_version != body.expected_version:
            raise HTTPException(
                409, "The submission changed. Check the latest draft and try again."
            )
    return run


@router.post("/signoff/submit", response_model=SignOffStatusRead)
def submit(
    run_id: uuid.UUID, body: SignOffDecision, db: DbSession, services: ServicesDep
) -> SignOffStatusRead:
    """The maker submits the reviewed run for checking."""
    run = _locked_submission(db, services, run_id, body)
    if db.info.get("exercise") and signoff.status(db, services.settings, run)["maker"]:
        raise HTTPException(409, "This draft was already submitted.")
    _decide(db, lambda: signoff.submit(db, run, actor_for(db, body.actor), body.rationale))
    return _status(db, services, run)


@router.post("/signoff/approve", response_model=SignOffStatusRead)
def approve(
    run_id: uuid.UUID, body: SignOffDecision, db: DbSession, services: ServicesDep
) -> SignOffStatusRead:
    """An authorised checker, not the maker, approves the submission as it stands."""
    run = _locked_submission(db, services, run_id, body)
    _decide(
        db,
        lambda: signoff.approve(
            db, services.settings, run, actor_for(db, body.actor), body.rationale
        ),
    )
    return _status(db, services, run)


@router.post("/signoff/reject", response_model=SignOffStatusRead)
def reject(
    run_id: uuid.UUID, body: SignOffDecision, db: DbSession, services: ServicesDep
) -> SignOffStatusRead:
    run = _locked_submission(db, services, run_id, body)
    if db.info.get("exercise") and signoff.status(db, services.settings, run)["checker"]:
        raise HTTPException(409, "This exercise was approved. Reset to try another decision.")
    _decide(
        db,
        lambda: signoff.reject(
            db, services.settings, run, actor_for(db, body.actor), body.rationale
        ),
    )
    return _status(db, services, run)


@router.post("/release", response_model=SignOffRead)
def release(
    run_id: uuid.UUID,
    body: SignOffDecision,
    db: DbSession,
    response: Response,
    services: ServicesDep,
) -> Any:
    """Final release: blocked (409) until an authorised checker approved the current content."""
    run = _locked_submission(db, services, run_id, body)
    row = _decide(
        db,
        lambda: signoff.release(
            db, services.settings, run, actor_for(db, body.actor), body.rationale
        ),
    )
    response.headers["Cache-Control"] = "no-store"
    return SignOffRead.model_validate(row)
