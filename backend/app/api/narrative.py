"""AI-generated analysis for the IC Note: inspect the evidence, generate drafts, review them.

Generation is off unless configured (AURIS_NARRATIVE_PROVIDER). Every paragraph is checked by
code before it is stored, and only a reviewer's accept puts it in the note as accepted. The
recommendation and the approval are never generated.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import DbSession, ServicesDep, actor_for
from app.api.review import _decide, _run
from app.narrative import LABEL, SECTIONS
from app.narrative.service import (
    NarrativeUnavailable,
    _live_inputs,
    configured_provider,
    current_sections,
    decide,
    evidence_pack,
    gate,
    generate,
    stale_reason,
    to_dict,
)
from app.schemas import Decision

router = APIRouter(prefix="/api/runs/{run_id}/narrative", tags=["narrative"])


class GenerateRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=128)


class NarrativeDecision(Decision):
    section_id: uuid.UUID


def _state(db: Session, services: Any, run_id: uuid.UUID) -> dict[str, Any]:
    settings = services.settings
    reason = None
    provider_name = None
    try:
        provider = configured_provider(settings)
        provider_name = provider.name
        gate(settings, provider)
    except NarrativeUnavailable as exc:
        reason = str(exc)
    rows = current_sections(db, run_id)
    active, metrics = _live_inputs(db, run_id) if rows else (set(), {})
    sections = []
    for row in rows:
        item = to_dict(row)
        if row.status in {"draft", "accepted"}:
            expired = stale_reason(row, active, metrics)
            if expired:
                item["status"], item["stale_reason"] = "stale", expired
        sections.append(item)
    return {
        "enabled": reason is None,
        "provider": provider_name,
        "reason": reason,
        "label": LABEL,
        "headings": {key: heading for key, heading, _ in SECTIONS},
        "sections": sections,
    }


@router.get("")
def narrative_state(run_id: uuid.UUID, db: DbSession, services: ServicesDep) -> dict[str, Any]:
    _run(db, run_id)
    return _state(db, services, run_id)


@router.get("/evidence")
def narrative_evidence(run_id: uuid.UUID, db: DbSession, services: ServicesDep) -> dict[str, Any]:
    """Exactly what a generation would send now (after the confidentiality gate)."""
    _run(db, run_id)
    try:
        pack = evidence_pack(db, services.settings, run_id)
    except NarrativeUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {**pack.public(), "inputs_hash": pack.inputs_hash}


@router.post("", status_code=201)
def narrative_generate(
    run_id: uuid.UUID, body: GenerateRequest, db: DbSession, services: ServicesDep
) -> dict[str, Any]:
    run = _run(db, run_id, lock=True)
    try:
        _decide(db, lambda: generate(db, services.settings, run, actor_for(db, body.actor)))
    except NarrativeUnavailable as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _state(db, services, run_id)


@router.post("/{section_key}/accept")
def narrative_accept(
    run_id: uuid.UUID,
    section_key: str,
    body: NarrativeDecision,
    db: DbSession,
    services: ServicesDep,
) -> dict[str, Any]:
    run = _run(db, run_id, lock=True)
    _decide(
        db,
        lambda: decide(
            db,
            run,
            section_key,
            body.section_id,
            actor_for(db, body.actor),
            body.rationale,
            accept=True,
        ),
    )
    return _state(db, services, run_id)


@router.post("/{section_key}/reject")
def narrative_reject(
    run_id: uuid.UUID,
    section_key: str,
    body: NarrativeDecision,
    db: DbSession,
    services: ServicesDep,
) -> dict[str, Any]:
    run = _run(db, run_id, lock=True)
    _decide(
        db,
        lambda: decide(
            db,
            run,
            section_key,
            body.section_id,
            actor_for(db, body.actor),
            body.rationale,
            accept=False,
        ),
    )
    return _state(db, services, run_id)
