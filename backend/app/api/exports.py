"""Draft reports and audit downloads; the released package once a run is signed off."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response

from app.api.deps import DbSession, ServicesDep
from app.exports.audit import build_audit
from app.exports.data import ExportData, load_export
from app.exports.ic_note import build_ic_note
from app.exports.ic_note_pdf import build_ic_note_pdf
from app.exports.workbook import build_review_report, build_workbook
from app.models import Run, RunStatus, SignOff
from app.review.signoff import current_release

router = APIRouter(prefix="/api/runs", tags=["exports"])

_EXPORTABLE = {RunStatus.COMPLETED, RunStatus.INTERRUPTED}

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _begin_snapshot(db: DbSession) -> None:
    # A reviewer or a calculation job may write while the export reads its related tables.
    # Keep all selects in the same snapshot, then release it before building the files.
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    elif dialect == "sqlite":
        # Python's legacy sqlite3 transaction mode doesn't begin a transaction on SELECT.
        db.connection().exec_driver_sql("BEGIN")


def _completed(db: DbSession, run_id: uuid.UUID) -> ExportData:
    if not db.in_transaction():
        _begin_snapshot(db)
    data = load_export(db, run_id)
    if data is None:
        raise HTTPException(status_code=404, detail="run not found")
    # Drafts are for review, so a run waiting at its review gate exports too.
    if data.run.status not in _EXPORTABLE:
        raise HTTPException(
            status_code=409,
            detail=f"run is {data.run.status.value}; only a completed or interrupted "
            "(under review) run exports drafts",
        )
    db.expunge_all()
    db.rollback()
    return data


def _file(content: bytes, media_type: str, name: str) -> Response:
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


def _name(data: ExportData, kind: str, extension: str) -> str:
    tag = "SYNTHETIC_DRAFT" if data.synthetic else "DRAFT"
    return f"AURIS_{kind}_{tag}_{str(data.run.id)[:8]}.{extension}"


@router.get("/{run_id}/exports/ipo-working.xlsx")
def ipo_working(run_id: uuid.UUID, db: DbSession) -> Response:
    data = _completed(db, run_id)
    return _file(build_workbook(data), XLSX, _name(data, "IPO_Working", "xlsx"))


@router.get("/{run_id}/exports/ic-note.docx")
def ic_note(run_id: uuid.UUID, db: DbSession) -> Response:
    data = _completed(db, run_id)
    return _file(build_ic_note(data), DOCX, _name(data, "IC_Note", "docx"))


@router.get("/{run_id}/exports/ic-note.pdf")
def ic_note_pdf(run_id: uuid.UUID, db: DbSession) -> Response:
    data = _completed(db, run_id)
    return _file(build_ic_note_pdf(data), "application/pdf", _name(data, "IC_Note", "pdf"))


@router.get("/{run_id}/exports/exceptions-compliance.xlsx")
def review_report(run_id: uuid.UUID, db: DbSession) -> Response:
    data = _completed(db, run_id)
    return _file(build_review_report(data), XLSX, _name(data, "Exceptions_Compliance", "xlsx"))


@router.get("/{run_id}/exports/audit.zip")
def audit(run_id: uuid.UUID, db: DbSession) -> Response:
    data = _completed(db, run_id)
    return _file(build_audit(data), "application/zip", _name(data, "Audit", "zip"))


@router.get("/{run_id}/exports/release.zip")
def released_package(run_id: uuid.UUID, db: DbSession, services: ServicesDep) -> Response:
    """The released audit package: only after maker-checker approval and release (409 before).

    It carries the release record (maker, checker, content hash) and every policy outcome,
    pending and failed ones included.
    """
    _begin_snapshot(db)
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    record = current_release(db, services.settings, run)
    if record is None:
        raise HTTPException(
            status_code=409,
            detail="no release covers this run as it stands: it needs an authorised approval "
            "and a release on the current content",
        )
    approval = db.get(SignOff, record.parent_id) if record.parent_id else None
    maker = db.get(SignOff, approval.parent_id) if approval and approval.parent_id else None
    release_info = {
        "release_id": str(record.id),
        "released_by": record.actor,
        "released_at": record.created_at.isoformat(),
        "content_hash": record.content_hash,
        "approved_by": approval.actor if approval else None,
        "approved_at": approval.created_at.isoformat() if approval else None,
        "submitted_by": maker.actor if maker else None,
        "submitted_at": maker.created_at.isoformat() if maker else None,
        "summary": record.summary,
    }
    data = _completed(db, run_id)
    tag = "SYNTHETIC_RELEASE" if data.synthetic else "RELEASE"
    return _file(
        build_audit(data, release=release_info),
        "application/zip",
        f"AURIS_Audit_{tag}_{str(data.run.id)[:8]}.zip",
    )
