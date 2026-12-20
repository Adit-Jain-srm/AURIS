"""Run-scoped calculation execution and persisted result retrieval."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import DbSession
from app.calculations.contracts import CalculationResult
from app.calculations.service import PeriodChoice, refresh_run_metrics
from app.calculations.what_if import price_what_if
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


class WhatIfFigure(BaseModel):
    value: str | None
    status: str
    blocking_reasons: list[str]


class WhatIfRead(BaseModel):
    price: str | None
    floor: str | None
    cap: str | None
    pe: WhatIfFigure | None
    market_cap: WhatIfFigure | None
    mcap_min: str | None
    blocked: str | None
    saved: bool = False  # always False: a what-if never writes anything


def _figure(result: CalculationResult | None) -> WhatIfFigure | None:
    if result is None:
        return None
    return WhatIfFigure(
        value=None if result.value is None else str(result.value),
        status=result.status.value,
        blocking_reasons=[reason.value for reason in result.blocking_reasons],
    )


@router.get("/what-if", response_model=WhatIfRead)
def what_if(
    run_id: uuid.UUID,
    db: DbSession,
    price: Annotated[
        Decimal | None, Query(gt=0, le=1_000_000, description="INR per share; default the cap")
    ] = None,
) -> WhatIfRead:
    """P/E and post-issue market cap at another price, from the run's own facts. Read-only."""
    if db.get(Run, run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    result = price_what_if(db, run_id, price)
    db.rollback()  # nothing was written; make sure nothing ever is
    return WhatIfRead(
        price=None if result.price is None else str(result.price),
        floor=None if result.floor is None else str(result.floor),
        cap=None if result.cap is None else str(result.cap),
        pe=_figure(result.pe),
        market_cap=_figure(result.market_cap),
        mcap_min=None if result.mcap_min is None else str(result.mcap_min),
        blocked=result.blocked,
    )
