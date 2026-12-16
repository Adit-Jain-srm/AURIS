"""Appraisal workflow (LangGraph), checkpointed per run.

    START ─▶ ingest_document ×N ─▶ dispatch ─▶ extract_document ×N ─▶ aggregate ─▶ record_manifest
             (one per document)                (one worker per document:     (validate, check,
                                                rhp, offer_ads, market,       reconcile, store)
                                                anchor, rating, policy,
                                                exposure)

* ingest_document fingerprints, reads text, OCRs scanned pages and cuts evidence (per document).
* extract_document is an extraction worker: it reads one document into typed candidates and
  returns a `WorkerOutput` (app.extraction.contract), JSON-safe so it is checkpointed as is.
  Workers run in parallel and write nothing to the database.
* aggregate validates every worker output against the contract, then checks documents and
  values, reconciles competing sources and stores candidates, canonical facts and exceptions.

Every step is checkpointed under the run's thread id, so a run interrupted after its workers
finished resumes at aggregation instead of reading the documents again.
Planned (Sprint 1-2), after aggregate: calculate -> evaluate_policy -> human_review -> report.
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
from app.extraction.contract import WorkerOutput
from app.extraction.service import aggregate_outputs
from app.extraction.service import extract_document as extract_document_worker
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

WORKFLOW_VERSION = "workflow-0.3.0"


class RunState(TypedDict):
    run_id: str
    document_ids: list[str]
    ingested: Annotated[list[dict[str, Any]], operator.add]
    # One WorkerOutput (as JSON) per document, from the parallel extraction workers.
    worker_outputs: Annotated[list[dict[str, Any]], operator.add]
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

    def ingestion_done(state: RunState) -> dict[str, Any]:
        return {}  # a join: every ingest branch has finished

    def dispatch(state: RunState) -> list[Send]:
        """One extraction worker per document, once every document is ingested."""
        return [
            Send("extract_document", {"run_id": state["run_id"], "document_id": document_id})
            for document_id in state["document_ids"]
        ]

    def extract_document(task: DocumentTask) -> dict[str, Any]:
        with services.session_factory() as session:
            output = extract_document_worker(
                session,
                services.store,
                services.settings,
                uuid.UUID(task["document_id"]),
                fallback=services.fallback,
            )
        return {"worker_outputs": [output.model_dump(mode="json")]}

    def aggregate(state: RunState) -> dict[str, Any]:
        """Validate the workers' typed outputs, then check, reconcile and store them."""
        outputs = [WorkerOutput.model_validate(item) for item in state["worker_outputs"]]
        # Keep the run's document order, whatever order the workers finished in.
        order = {d: i for i, d in enumerate(state["document_ids"])}
        outputs.sort(key=lambda o: order.get(o.document_id, len(order)))
        with services.session_factory() as session:
            outcome = aggregate_outputs(
                session, services.settings, uuid.UUID(state["run_id"]), outputs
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
    graph.add_node("dispatch", ingestion_done)
    graph.add_node(
        "extract_document",
        extract_document,  # type: ignore[arg-type]
        input_schema=DocumentTask,
    )
    graph.add_node("aggregate", aggregate)
    graph.add_node("record_manifest", record_manifest)
    graph.add_conditional_edges(START, fan_out, ["ingest_document"])
    graph.add_edge("ingest_document", "dispatch")
    graph.add_conditional_edges("dispatch", dispatch, ["extract_document"])
    graph.add_edge("extract_document", "aggregate")
    graph.add_edge("aggregate", "record_manifest")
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


def _drive(services: Services, run_id: uuid.UUID, *, resume: bool) -> None:
    with services.session_factory() as session:
        run = session.get(Run, run_id)
        if run is None:
            return
        run.status = RunStatus.RUNNING
        run.error = None
        session.commit()
        thread_id, document_ids = run.thread_id, list(run.document_ids)

    config = {"configurable": {"thread_id": thread_id}}
    status, error = RunStatus.COMPLETED, None
    try:
        if resume:
            # Continue from the last checkpoint: finished steps (ingestion, each extraction
            # worker) are not run again.
            services.workflow.invoke(None, config=config)
        else:
            services.workflow.invoke(
                {
                    "run_id": str(run_id),
                    "document_ids": document_ids,
                    "ingested": [],
                    "worker_outputs": [],
                    "extraction": {},
                },
                config=config,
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


def execute_run(services: Services, run_id: uuid.UUID) -> None:
    """Background job: run the workflow for one Run and record the outcome."""
    _drive(services, run_id, resume=False)


def can_resume(services: Services, thread_id: str) -> bool:
    """True when the run's checkpoint has steps still to do."""
    state = services.workflow.get_state({"configurable": {"thread_id": thread_id}})
    return bool(state.next)


def resume_run(services: Services, run_id: uuid.UUID) -> None:
    """Background job: continue a failed or interrupted run from its last checkpoint."""
    _drive(services, run_id, resume=True)
