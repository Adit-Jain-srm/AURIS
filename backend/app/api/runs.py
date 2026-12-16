"""Appraisal runs (workflow executions)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlalchemy import select

from app.api.deps import DbSession, ServicesDep
from app.models import Document, Run, RunStatus
from app.schemas import RunCreate, RunRead
from app.workflow.graph import can_resume, execute_run, resume_run

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.post("", status_code=202, response_model=RunRead)
def create_run(
    body: RunCreate, background: BackgroundTasks, services: ServicesDep, db: DbSession
) -> Run:
    document_ids = list(dict.fromkeys(body.document_ids))  # de-duplicate, keep order
    found = set(db.scalars(select(Document.id).where(Document.id.in_(document_ids))))
    missing = [str(d) for d in document_ids if d not in found]
    if missing:
        raise HTTPException(
            status_code=404, detail={"message": "unknown documents", "ids": missing}
        )
    run = Run(
        status=RunStatus.CREATED,
        thread_id=str(uuid.uuid4()),
        document_ids=[str(d) for d in document_ids],
    )
    db.add(run)
    db.commit()
    background.add_task(execute_run, services, run.id)
    return run


@router.get("", response_model=list[RunRead])
def list_runs(db: DbSession) -> list[Run]:
    return list(db.scalars(select(Run).order_by(Run.created_at.desc())))


@router.get("/{run_id}", response_model=RunRead)
def get_run(run_id: uuid.UUID, db: DbSession) -> Run:
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


@router.post("/{run_id}/resume", status_code=202, response_model=RunRead)
def resume(
    run_id: uuid.UUID, background: BackgroundTasks, services: ServicesDep, db: DbSession
) -> Run:
    """Continue a failed or interrupted run from its last checkpoint (finished steps are kept)."""
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.status in {RunStatus.RUNNING, RunStatus.CREATED}:
        raise HTTPException(status_code=409, detail="the run is still in progress")
    if not can_resume(services, run.thread_id):
        raise HTTPException(
            status_code=409,
            detail="nothing to resume: the run has no unfinished checkpoint "
            "(it finished, or the server restarted without a PostgreSQL checkpointer)",
        )
    background.add_task(resume_run, services, run.id)
    return run
