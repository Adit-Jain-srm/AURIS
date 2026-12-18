"""Appraisal runs (workflow executions)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlalchemy import select

from app.api.deps import DbSession, ServicesDep, actor_for
from app.models import (
    Document,
    ReviewAction,
    ReviewEvent,
    Run,
    RunStatus,
    SignOff,
    SignOffStage,
    SignOffStatus,
)
from app.schemas import CheckpointRead, ResumeRequest, RunCreate, RunRead, RunSummary

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.post("", status_code=202, response_model=RunRead)
def create_run(
    body: RunCreate, background: BackgroundTasks, services: ServicesDep, db: DbSession
) -> Run:
    from app.workflow.graph import execute_run, thread_id_for

    document_ids = list(dict.fromkeys(body.document_ids))  # de-duplicate, keep order
    found = set(db.scalars(select(Document.id).where(Document.id.in_(document_ids))))
    missing = [str(d) for d in document_ids if d not in found]
    if missing:
        raise HTTPException(
            status_code=404, detail={"message": "unknown documents", "ids": missing}
        )
    run_id = uuid.uuid4()
    run = Run(
        id=run_id,
        status=RunStatus.CREATED,
        # Checkpoints are keyed by the run, so the same workflow resumes after a restart.
        thread_id=thread_id_for(run_id),
        document_ids=[str(d) for d in document_ids],
    )
    db.add(run)
    db.commit()
    background.add_task(execute_run, services, run.id)
    return run


@router.get("", response_model=list[RunSummary])
def list_runs(db: DbSession) -> list[RunSummary]:
    runs = {
        run.id: RunSummary.model_validate(run)
        for run in db.scalars(select(Run).order_by(Run.created_at.desc()))
    }
    # Do not load sign-off summaries or re-hash every appraisal on each dashboard refresh.
    rows = db.execute(
        select(SignOff.run_id, SignOff.stage, SignOff.status)
        .where(SignOff.status != SignOffStatus.SUPERSEDED)
        .order_by(SignOff.created_at.desc(), SignOff.id.desc())
    )
    for run_id, stage, status in rows:
        run = runs.get(run_id)
        if not run or run.review_stage is not None:
            continue
        if status == SignOffStatus.REJECTED:
            run.review_stage = "rejected"
        elif status == SignOffStatus.INVALIDATED:
            run.review_stage = "changed"
        elif stage == SignOffStage.RELEASE:
            run.review_stage = "released"
        elif stage == SignOffStage.CHECKER:
            run.review_stage = "approved"
        else:
            run.review_stage = "submitted"
    return list(runs.values())


@router.get("/{run_id}", response_model=RunRead)
def get_run(run_id: uuid.UUID, db: DbSession) -> Run:
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


@router.post("/{run_id}/resume", status_code=202, response_model=RunRead)
def resume(
    run_id: uuid.UUID,
    background: BackgroundTasks,
    services: ServicesDep,
    db: DbSession,
    body: ResumeRequest | None = None,
) -> Run:
    """Continue a failed or interrupted run from its last checkpoint (finished steps are kept).

    An interrupted run continues at its review gate: reviewer-supplied facts are re-verified,
    dependent results recomputed, and the gate checked again. If anything material is still
    open, the run is interrupted again with what remains.
    """
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.status in {RunStatus.RUNNING, RunStatus.CREATED}:
        raise HTTPException(status_code=409, detail="the run is still in progress")
    from app.workflow.graph import can_resume, pending_interrupts, resume_run

    if not can_resume(services, run.thread_id):
        raise HTTPException(
            status_code=409,
            detail="nothing to resume: the run has no unfinished checkpoint "
            "(it finished, or the server restarted without a durable checkpointer)",
        )
    actor = actor_for(db, body.actor if body else None)
    decision: dict[str, str | None] = {
        "actor": actor or None,
        "note": body.note if body else None,
    }
    if actor and pending_interrupts(services, run.thread_id):
        db.add(
            ReviewEvent(
                run_id=run.id,
                actor=actor,
                action=ReviewAction.RESUME,
                target_type="run",
                target_id=str(run.id),
                before={"status": run.status.value},
                after={"thread_id": run.thread_id},
                rationale=(body.note if body else None) or "resumed after review",
            )
        )
        db.commit()
    background.add_task(resume_run, services, run.id, decision)
    return run


@router.get("/{run_id}/checkpoint", response_model=CheckpointRead)
def checkpoint(run_id: uuid.UUID, services: ServicesDep, db: DbSession) -> CheckpointRead:
    """Where the run's LangGraph thread stands: next steps and what it is waiting for."""
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    from app.workflow.graph import checkpoint_info

    return CheckpointRead(**checkpoint_info(services, run.thread_id))
