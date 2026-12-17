"""Run-scoped calculation execution and persisted result retrieval."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import DbSession
from app.calculations.service import PeriodChoice, refresh_run_metrics
from app.models import Metric, Run
from app.schemas import MetricRead

router = APIRouter(prefix="/api/runs/{run_id}", tags=["metrics"])


@router.post("/calculations", response_model=list[MetricRead])
def calculate_run_metrics(
    run_id: uuid.UUID,
    db: DbSession,
    current_period: str | None = None,
    prior_period: str | None = None,
) -> list[Metric]:
    if db.get(Run, run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    try:
        rows = refresh_run_metrics(db, run_id, PeriodChoice(current_period, prior_period))
        db.commit()
        return list(rows)
    except (SQLAlchemyError, RuntimeError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=500, detail="calculation results could not be persisted"
        ) from exc


@router.get("/metrics", response_model=list[MetricRead])
def run_metrics(run_id: uuid.UUID, db: DbSession) -> list[Metric]:
    if db.get(Run, run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return list(
        db.scalars(
            select(Metric)
            .where(Metric.run_id == run_id)
            .order_by(Metric.metric_key, Metric.revision, Metric.computed_at)
        )
    )
