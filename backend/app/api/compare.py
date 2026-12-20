"""Compare two runs. Read-only."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import DbSession
from app.models import Run
from app.review.compare import compare_runs

router = APIRouter(prefix="/api/runs/{run_id}", tags=["compare"])


@router.get("/compare")
def compare(
    run_id: uuid.UUID, db: DbSession, base: Annotated[uuid.UUID | None, Query()] = None
) -> dict[str, Any]:
    """What changed from the `base` run, or (no base) since this run was first read."""
    if db.get(Run, run_id) is None or (base is not None and db.get(Run, base) is None):
        raise HTTPException(status_code=404, detail="run not found")
    if base == run_id:
        raise HTTPException(status_code=422, detail="choose a different run to compare with")
    return asdict(compare_runs(db, run_id, base))
