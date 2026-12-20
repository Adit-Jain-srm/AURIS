"""Extracted facts: the field catalogue, a run's facts and exceptions, coverage, and sources."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select

from app.api.deps import DbSession
from app.extraction.catalog import all_specs
from app.extraction.contract import json_schemas
from app.models import (
    Evidence,
    ExceptionKind,
    ExceptionStatus,
    ExtractedField,
    FieldRole,
    ReviewException,
    Run,
    Severity,
    ValidationStatus,
)
from app.review.facts import active_canonical, superseded_ids
from app.schemas import (
    CoverageRead,
    EvidenceRead,
    ExceptionRead,
    ExtractedFieldRead,
    FieldDetail,
    FieldSpecRead,
    GroupCoverage,
    MissingField,
)

router = APIRouter(prefix="/api", tags=["facts"])

_SEVERITY_ORDER = {
    Severity.BLOCKING: 0,
    Severity.CRITICAL: 1,
    Severity.CONDITIONAL: 2,
    Severity.INFORMATIONAL: 3,
}


def _require_run(db: DbSession, run_id: uuid.UUID) -> Run:
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


@router.get("/catalog/schema")
def worker_contract_schema() -> dict[str, Any]:
    """JSON Schema of the extraction-worker contract (WorkerOutput, CandidateRecord)."""
    return json_schemas()


@router.get("/catalog/fields", response_model=list[FieldSpecRead])
def field_catalog() -> list[FieldSpecRead]:
    return [
        FieldSpecRead(
            key=s.key,
            label=s.label,
            group=s.group,
            kind=s.kind,
            unit=s.unit.value,
            description=s.description,
            periodic=s.periodic,
            mandatory=s.mandatory,
            if_missing=s.if_missing,
            sources=[[d.value for d in tier] for tier in s.tiers],
            entity_scoped=s.entity_scoped,
            multi=s.multi,
            section=s.section,
        )
        for s in all_specs()
    ]


@router.get("/runs/{run_id}/fields", response_model=list[ExtractedFieldRead])
def run_fields(
    run_id: uuid.UUID,
    db: DbSession,
    role: FieldRole = FieldRole.CANONICAL,
    key: str | None = None,
    group: str | None = None,
    status: ValidationStatus | None = None,
    document_id: uuid.UUID | None = None,
    include_superseded: bool = False,
    limit: int = Query(default=2000, ge=1, le=10000),
) -> list[ExtractedField]:
    _require_run(db, run_id)
    query = select(ExtractedField).where(
        ExtractedField.run_id == run_id, ExtractedField.role == role
    )
    if role == FieldRole.CANONICAL and not include_superseded:
        # A reviewer correction supersedes a fact; by default list only the current ones.
        query = query.where(ExtractedField.id.not_in(superseded_ids(run_id)))
    if key:
        query = query.where(ExtractedField.field_key == key)
    if group:
        query = query.where(ExtractedField.field_key.like(f"{group}.%"))
    if status:
        query = query.where(ExtractedField.validation_status == status)
    if document_id:
        query = query.where(ExtractedField.document_id == document_id)
    query = query.order_by(
        ExtractedField.field_key, ExtractedField.period_end, ExtractedField.entity
    ).limit(limit)
    return list(db.scalars(query))


@router.get("/runs/{run_id}/exceptions", response_model=list[ExceptionRead])
def run_exceptions(
    run_id: uuid.UUID,
    db: DbSession,
    severity: Severity | None = None,
    kind: ExceptionKind | None = None,
    status: ExceptionStatus | None = None,
) -> list[ReviewException]:
    _require_run(db, run_id)
    query = select(ReviewException).where(ReviewException.run_id == run_id)
    if severity:
        query = query.where(ReviewException.severity == severity)
    if kind:
        query = query.where(ReviewException.kind == kind)
    if status:
        query = query.where(ReviewException.status == status)
    rows = list(db.scalars(query))
    return sorted(rows, key=lambda r: (_SEVERITY_ORDER[r.severity], r.kind.value, r.title))


@router.get("/runs/{run_id}/coverage", response_model=CoverageRead)
def run_coverage(run_id: uuid.UUID, db: DbSession) -> CoverageRead:
    _require_run(db, run_id)
    found_keys = set(
        db.scalars(select(ExtractedField.field_key).where(active_canonical(run_id)).distinct())
    )
    mandatory = [s for s in all_specs() if s.mandatory]
    groups: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for spec in mandatory:
        groups[spec.group][0] += 1
        groups[spec.group][1] += spec.key in found_keys
    count = lambda role: int(  # noqa: E731
        db.scalar(
            select(func.count())
            .select_from(ExtractedField)
            .where(ExtractedField.run_id == run_id, ExtractedField.role == role)
        )
        or 0
    )
    needing_review = int(
        db.scalar(
            select(func.count())
            .select_from(ExtractedField)
            .where(
                active_canonical(run_id),
                ExtractedField.validation_status == ValidationStatus.NEEDS_REVIEW,
            )
        )
        or 0
    )
    open_by_severity = Counter(
        sev.value
        for sev in db.scalars(
            select(ReviewException.severity).where(
                ReviewException.run_id == run_id, ReviewException.status == ExceptionStatus.OPEN
            )
        )
    )
    return CoverageRead(
        mandatory_total=len(mandatory),
        mandatory_found=sum(1 for s in mandatory if s.key in found_keys),
        missing=[
            MissingField(key=s.key, label=s.label, severity=s.if_missing)
            for s in mandatory
            if s.key not in found_keys
        ],
        by_group=[GroupCoverage(group=g, total=t, found=f) for g, (t, f) in sorted(groups.items())],
        candidates=count(FieldRole.CANDIDATE),
        # Facts the run relies on now: a corrected value counts once, not twice.
        canonical=int(
            db.scalar(
                select(func.count()).select_from(ExtractedField).where(active_canonical(run_id))
            )
            or 0
        ),
        needing_review=needing_review,
        open_exceptions=dict(open_by_severity),
    )


@router.get("/fields/{field_id}", response_model=FieldDetail)
def field_detail(field_id: uuid.UUID, db: DbSession) -> FieldDetail:
    row = db.get(ExtractedField, field_id)
    if row is None:
        raise HTTPException(status_code=404, detail="field not found")
    selected = (
        db.get(ExtractedField, row.selected_candidate_id) if row.selected_candidate_id else None
    )
    details = row.details or {}

    def load(ids: object) -> list[ExtractedField]:
        wanted = [uuid.UUID(str(i)) for i in ids] if isinstance(ids, list) else []
        if not wanted:
            return []
        return list(db.scalars(select(ExtractedField).where(ExtractedField.id.in_(wanted))))

    supporting, competing = load(details.get("supporting")), load(details.get("competing"))
    evidence_ids = {
        r.evidence_id for r in [row, selected, *supporting, *competing] if r and r.evidence_id
    }
    evidence = (
        list(db.scalars(select(Evidence).where(Evidence.id.in_(evidence_ids))))
        if evidence_ids
        else []
    )
    return FieldDetail(
        field=ExtractedFieldRead.model_validate(row),
        selected=ExtractedFieldRead.model_validate(selected) if selected else None,
        supporting=[ExtractedFieldRead.model_validate(r) for r in supporting],
        competing=[ExtractedFieldRead.model_validate(r) for r in competing],
        evidence=[EvidenceRead.model_validate(e) for e in evidence],
    )
