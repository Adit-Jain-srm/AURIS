"""Red flags for a run. Read-only."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException

from app.api.deps import DbSession
from app.models import Run
from app.review.red_flags import red_flags
from app.review.self_check import self_check

router = APIRouter(prefix="/api/runs/{run_id}", tags=["red-flags"])


@router.get("/red-flags")
def read_red_flags(run_id: uuid.UUID, db: DbSession) -> list[dict[str, Any]]:
    """Patterns worth questioning, each with the pages behind it."""
    if db.get(Run, run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return [asdict(check) for check in red_flags(db, run_id)]


@router.get("/self-check")
def read_self_check(run_id: uuid.UUID, db: DbSession) -> list[dict[str, Any]]:
    """Whether the totals that were read agree with their parts."""
    if db.get(Run, run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return [asdict(identity) for identity in self_check(db, run_id)]
