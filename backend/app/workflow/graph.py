"""Appraisal workflow (LangGraph), checkpointed per run.

Graph: START -> ingest_document (a branch per document) -> extract_fields -> record_manifest -> END

extract_fields reads every document into cited facts, checks them against each other and
reconciles competing sources (see app.extraction). Planned (Sprint 1-2), after it:
    calculate -> evaluate_policy -> human_review (interrupt) -> report
"""

from __future__ import annotations

import logging
import operator
import uuid
from collections.abc import Callable
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from sqlalchemy import func, select

from app.config import Settings
from app.extraction.service import run_field_extraction
from app.ingestion import INGEST_VERSION
from app.ingestion.pipeline import run_extraction
from app.models import (
    Document,
    DocumentPage,
    DocumentStatus,
    OcrStatus,
    PageKind,
    Run,
    RunStatus,
    utcnow,
)
from app.services import Services

logger = logging.getLogger(__name__)

WORKFLOW_VERSION = "workflow-0.2.0"


class RunState(TypedDict):
    run_id: str
    document_ids: list[str]
    ingested: Annotated[list[dict[str, Any]], operator.add]
    extraction: dict[str, Any]


class DocumentTask(TypedDict):
    run_id: str
    document_id: str


def _document_summary(services: Services, document_id: uuid.UUID) -> dict[str, Any]:
    with services.session_factory() as session:
        document = session.get(Document, document_id)
        if document is None:
            return {"document_id": str(document_id), "status": "missing"}

        def count(*conditions: Any) -> int:
            query = (
                select(func.count())
                .select_from(DocumentPage)
                .where(DocumentPage.document_id == document_id, *conditions)
            )
            return int(session.scalar(query) or 0)

        return {
            "document_id": str(document.id),
            "filename": document.filename,
            "doc_type": document.doc_type.value,
            "sha256": document.sha256,
            "is_synthetic": document.is_synthetic,
            "status": document.status.value,
            "page_count": document.page_count,
            "scanned_pages": count(DocumentPage.kind == PageKind.SCANNED),
            "pages_needing_ocr_review": count(
                DocumentPage.ocr_status.in_([OcrStatus.UNAVAILABLE, OcrStatus.FAILED])
            ),
            "extractor_version": document.extractor_version,
        }


def _review_required(extraction: dict[str, Any] | None) -> bool:
    """True when a person has something to look at before anything is relied on."""
    if not extraction:
        return True
    severities = extraction.get("exceptions_by_severity") or {}
    open_items = sum(n for sev, n in severities.items() if sev != "informational")
    return bool(open_items or extraction.get("facts_needing_review"))


def build_workflow(services: Services, checkpointer: BaseCheckpointSaver[Any]) -> Any:
    def fan_out(state: RunState) -> list[Send]:
        return [
            Send("ingest_document", {"run_id": state["run_id"], "document_id": document_id})
            for document_id in state["document_ids"]
        ]

    def ingest_document(task: DocumentTask) -> dict[str, Any]:
        document_id = uuid.UUID(task["document_id"])
        with services.session_factory() as session:
            document = session.get(Document, document_id)
            needs_extraction = document is not None and document.status in {
                DocumentStatus.REGISTERED,
                DocumentStatus.FAILED,
            }
        if needs_extraction:
            run_extraction(
                services.session_factory,
                services.store,
                services.settings,
                services.ocr_engine,
                document_id,
            )
        return {"ingested": [_document_summary(services, document_id)]}

    def extract_fields(state: RunState) -> dict[str, Any]:
        """Read every document into cited facts, check them, reconcile them, store the result."""
        run_id = uuid.UUID(state["run_id"])
        with services.session_factory() as session:
            outcome = run_field_extraction(
                session,
                services.store,
                services.settings,
                run_id,
                [uuid.UUID(d) for d in state["document_ids"]],
            )
            session.commit()
        return {"extraction": outcome.as_manifest()}

    def record_manifest(state: RunState) -> dict[str, Any]:
        issues = [
            f"{item.get('filename', item['document_id'])}: {item['status']}"
            for item in state["ingested"]
            if item["status"] != DocumentStatus.EXTRACTED.value
        ] + [
            f"{item['filename']}: {item['pages_needing_ocr_review']} scanned page(s) not OCR'd"
            for item in state["ingested"]
            if item.get("pages_needing_ocr_review")
        ]
        with services.session_factory() as session:
            run = session.get(Run, uuid.UUID(state["run_id"]))
            if run is not None:
                run.manifest = {
                    "workflow_version": WORKFLOW_VERSION,
                    "ingest_version": INGEST_VERSION,
                    "ocr_engine": services.ocr_engine.name if services.ocr_engine else None,
                    "documents": sorted(state["ingested"], key=lambda d: d["document_id"]),
                    "issues": issues,
                    "extraction": state.get("extraction"),
                    "review_required": _review_required(state.get("extraction")),
                }
                session.commit()
        return {}

    graph = StateGraph(RunState)
    # LangGraph's overloads do not accept a TypedDict input_schema for a Send() target;
    # it works at runtime (covered by tests/test_workflow.py).
    graph.add_node(
        "ingest_document",
        ingest_document,
        input_schema=DocumentTask,
    )  # type: ignore[call-overload]
    graph.add_node("extract_fields", extract_fields)
    graph.add_node("record_manifest", record_manifest)
    graph.add_conditional_edges(START, fan_out, ["ingest_document"])
    graph.add_edge("ingest_document", "extract_fields")
    graph.add_edge("extract_fields", "record_manifest")
    graph.add_edge("record_manifest", END)
    return graph.compile(checkpointer=checkpointer)


def build_checkpointer(settings: Settings) -> tuple[BaseCheckpointSaver[Any], Callable[[], None]]:
    """PostgreSQL checkpoints (resumable across restarts) or in-memory for SQLite/dev."""
    if not settings.is_postgres:
        return InMemorySaver(), lambda: None

    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    conninfo = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    pool: ConnectionPool[Any] = ConnectionPool(
        conninfo,
        min_size=1,
        max_size=5,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )
    saver = PostgresSaver(pool)
    saver.setup()
    return saver, pool.close


def execute_run(services: Services, run_id: uuid.UUID) -> None:
    """Background job: run the workflow for one Run and record the outcome."""
    with services.session_factory() as session:
        run = session.get(Run, run_id)
        if run is None:
            return
        run.status = RunStatus.RUNNING
        session.commit()
        thread_id, document_ids = run.thread_id, list(run.document_ids)

    status, error = RunStatus.COMPLETED, None
    try:
        services.workflow.invoke(
            {"run_id": str(run_id), "document_ids": document_ids, "ingested": [], "extraction": {}},
            config={"configurable": {"thread_id": thread_id}},
        )
    except Exception as exc:
        logger.exception("run %s failed", run_id)
        status, error = RunStatus.FAILED, f"{type(exc).__name__}: {exc}"[:2000]

    with services.session_factory() as session:
        run = session.get(Run, run_id)
        if run is not None:
            run.status = status
            run.error = error
            run.finished_at = utcnow()
            session.commit()
