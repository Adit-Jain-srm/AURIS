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

After the manifest, the run calculates its metrics, evaluates the policy rules and reaches
the **review gate**:

    record_manifest ─▶ calculate ─▶ evaluate_policy ─▶ review_gate ──(clear)──▶ finalize
                                                          ▲    │ open: blocking missing
                                                          │    ▼ evidence, material conflict,
                                                       reverify ◀─ await_review   stale data,
                                                                  (interrupt)  uncertain policy

At the gate the graph *interrupts* (LangGraph `interrupt`) and the run is `interrupted`.
Reviewers correct facts, waive or defer exceptions and record policy determinations through the
review API; each change propagates at once. Resuming re-verifies every reviewer-supplied fact,
recomputes what depends on it and checks the gate again: the same thread, from its checkpoint.

Every step is checkpointed under the run's thread id (`run:<run id>`), in PostgreSQL or, with
SQLite, in a SQLite checkpoint file, so a run resumes after a server restart, and a run
interrupted after its workers finished resumes at aggregation instead of reading the documents
again.
"""

from __future__ import annotations

import logging
import operator
import sqlite3
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt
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
    ExceptionKind,
    ExceptionStatus,
    OcrStatus,
    PageKind,
    ReviewException,
    Run,
    RunStatus,
    Severity,
    utcnow,
)
from app.services import Services

logger = logging.getLogger(__name__)

WORKFLOW_VERSION = "workflow-0.4.0"


class RunState(TypedDict):
    run_id: str
    document_ids: list[str]
    ingested: Annotated[list[dict[str, Any]], operator.add]
    # One WorkerOutput (as JSON) per document, from the parallel extraction workers.
    worker_outputs: Annotated[list[dict[str, Any]], operator.add]
    extraction: dict[str, Any]
    # Human review: how many times the gate interrupted, and the last gate decision.
    review_rounds: int
    review: dict[str, Any]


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

    def calculate(state: RunState) -> dict[str, Any]:
        """Deterministic metrics over the run's active facts (idempotent by snapshot)."""
        from app.calculations.service import refresh_run_metrics

        with services.session_factory() as session:
            refresh_run_metrics(session, uuid.UUID(state["run_id"]))
            session.commit()
        return {}

    def evaluate_policy(state: RunState) -> dict[str, Any]:
        from app.review.policy import evaluate_policies
        from app.review.propagation import refresh_sections

        with services.session_factory() as session:
            run_id = uuid.UUID(state["run_id"])
            evaluate_policies(session, run_id)
            refresh_sections(session, run_id)
            session.commit()
        return {}

    def review_gate(state: RunState) -> dict[str, Any]:
        """Check, from the database, whether anything material is unresolved."""
        from app.review.gates import open_gates, summarize

        with services.session_factory() as session:
            gates = open_gates(session, uuid.UUID(state["run_id"]))
        if not gates or not services.settings.review_interrupts:
            return {"review": {"gate": "clear", "deferred_to_sign_off": len(gates)}}
        return {
            "review": {
                "gate": "open",
                "round": int(state.get("review_rounds") or 0) + 1,
                "summary": summarize(gates),
                "gates": gates,
            }
        }

    def route_after_gate(state: RunState) -> str:
        return "finalize" if (state.get("review") or {}).get("gate") == "clear" else "await_review"

    def await_review(state: RunState) -> dict[str, Any]:
        """Interrupt for a person. Resuming always goes through re-verification next."""
        review = state.get("review") or {}
        decision = interrupt({"run_id": state["run_id"], **review})
        return {
            "review_rounds": int(review.get("round") or 1),
            "review": {"gate": "resumed", "resumed_with": decision},
        }

    def reverify(state: RunState) -> dict[str, Any]:
        """After review: re-verify reviewer-supplied facts, then recompute what depends on them."""
        from app.calculations.service import refresh_run_metrics
        from app.review.facts import active_fields, is_reviewer_row, verify_fact
        from app.review.policy import evaluate_policies
        from app.review.propagation import refresh_sections

        run_id = uuid.UUID(state["run_id"])
        failures: list[dict[str, Any]] = []
        with services.session_factory() as session:
            run = session.get(Run, run_id)
            assert run is not None
            for row in active_fields(session, run_id):
                if not is_reviewer_row(row):
                    continue
                verification = verify_fact(session, run, row)
                if verification.passed:
                    continue
                failures.append({"field_id": str(row.id), "issues": verification.issues})
                already = session.scalar(
                    select(ReviewException.id).where(
                        ReviewException.run_id == run_id,
                        ReviewException.kind == ExceptionKind.VALIDATION_FAILURE,
                        ReviewException.status == ExceptionStatus.OPEN,
                        ReviewException.title
                        == f"Reviewer value for {row.field_key} failed re-verification",
                    )
                )
                if already is None:
                    session.add(
                        ReviewException(
                            run_id=run_id,
                            kind=ExceptionKind.VALIDATION_FAILURE,
                            severity=Severity.BLOCKING,
                            status=ExceptionStatus.OPEN,
                            field_key=row.field_key,
                            title=f"Reviewer value for {row.field_key} failed re-verification",
                            detail="; ".join(verification.issues),
                            evidence_ids=[row.evidence_id] if row.evidence_id else [],
                            candidate_ids=[str(row.id)],
                            details={"verification": verification.as_dict()},
                        )
                    )
            refresh_run_metrics(session, run_id)
            evaluate_policies(session, run_id)
            refresh_sections(session, run_id)
            session.commit()
        return {"review": {**(state.get("review") or {}), "reverify_failures": failures}}

    def finalize(state: RunState) -> dict[str, Any]:
        from app.review.gates import open_gates, summarize

        with services.session_factory() as session:
            run = session.get(Run, uuid.UUID(state["run_id"]))
            if run is not None:
                manifest = dict(run.manifest or {})
                manifest["review"] = {
                    "rounds": int(state.get("review_rounds") or 0),
                    "gate": "clear",
                    "open_items": summarize(open_gates(session, run.id)),
                    "interrupts_enabled": services.settings.review_interrupts,
                }
                manifest.pop("review_gate", None)
                run.manifest = manifest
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
    graph.add_node("calculate", calculate)
    graph.add_node("evaluate_policy", evaluate_policy)
    graph.add_node("review_gate", review_gate)
    graph.add_node("await_review", await_review)
    graph.add_node("reverify", reverify)
    graph.add_node("finalize", finalize)
    graph.add_conditional_edges(START, fan_out, ["ingest_document"])
    graph.add_edge("ingest_document", "dispatch")
    graph.add_conditional_edges("dispatch", dispatch, ["extract_document"])
    graph.add_edge("extract_document", "aggregate")
    graph.add_edge("aggregate", "record_manifest")
    graph.add_edge("record_manifest", "calculate")
    graph.add_edge("calculate", "evaluate_policy")
    graph.add_edge("evaluate_policy", "review_gate")
    graph.add_conditional_edges("review_gate", route_after_gate, ["finalize", "await_review"])
    graph.add_edge("await_review", "reverify")
    graph.add_edge("reverify", "review_gate")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)


def _sqlite_checkpoint_path(settings: Settings) -> Path | None:
    if settings.checkpoint_path is not None:
        return settings.checkpoint_path
    prefix = "sqlite:///"
    if not settings.database_url.startswith(prefix):
        return None
    database = settings.database_url[len(prefix) :]
    if not database or database == ":memory:" or database.startswith("file::memory:"):
        return None
    path = Path(database)
    return path.with_name(f"{path.stem}-checkpoints.sqlite")


def build_checkpointer(settings: Settings) -> tuple[BaseCheckpointSaver[Any], Callable[[], None]]:
    """Durable checkpoints keyed by thread id, so interrupted runs survive a restart.

    PostgreSQL when the database is PostgreSQL; otherwise a SQLite checkpoint file next to the
    SQLite database. In-memory only for an in-memory database, or if the SQLite checkpointer
    package is missing (logged: such runs cannot resume after a restart).
    """
    if not settings.is_postgres:
        path = _sqlite_checkpoint_path(settings)
        if path is None:
            return InMemorySaver(), lambda: None
        try:
            from langgraph.checkpoint.sqlite import SqliteSaver
        except ImportError:  # pragma: no cover - the dependency is declared
            logger.warning(
                "langgraph-checkpoint-sqlite is not installed: checkpoints are in memory and "
                "interrupted runs will not survive a restart"
            )
            return InMemorySaver(), lambda: None
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(path), check_same_thread=False)
        sqlite_saver = SqliteSaver(connection)
        sqlite_saver.setup()
        return sqlite_saver, connection.close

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


def thread_id_for(run_id: uuid.UUID) -> str:
    """Checkpoints are keyed by the run: one LangGraph thread per run."""
    return f"run:{run_id}"


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def pending_interrupts(services: Services, thread_id: str) -> list[Any]:
    """The values the workflow is waiting on a person for (empty when not interrupted)."""
    state = services.workflow.get_state(_config(thread_id))
    found = list(getattr(state, "interrupts", ()) or ())
    if not found:
        for task in getattr(state, "tasks", ()) or ():
            found.extend(getattr(task, "interrupts", ()) or ())
    return [getattr(item, "value", item) for item in found]


def _drive(services: Services, run_id: uuid.UUID, *, resume: bool, decision: Any = None) -> None:
    with services.session_factory() as session:
        run = session.get(Run, run_id)
        if run is None:
            return
        run.status = RunStatus.RUNNING
        run.error = None
        session.commit()
        thread_id, document_ids = run.thread_id, list(run.document_ids)

    config = _config(thread_id)
    status, error = RunStatus.COMPLETED, None
    waiting: list[Any] = []
    try:
        if resume and pending_interrupts(services, thread_id):
            # Answer the review interrupt: the gate node re-runs and re-checks the database.
            services.workflow.invoke(Command(resume=decision or {}), config=config)
        elif resume:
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
                    "review_rounds": 0,
                    "review": {},
                },
                config=config,
            )
        waiting = pending_interrupts(services, thread_id)
        if waiting:
            status = RunStatus.INTERRUPTED
    except Exception as exc:
        logger.exception("run %s failed", run_id)
        status, error = RunStatus.FAILED, f"{type(exc).__name__}: {exc}"[:2000]

    with services.session_factory() as session:
        run = session.get(Run, run_id)
        if run is not None:
            run.status = status
            run.error = error
            if status == RunStatus.INTERRUPTED:
                manifest = dict(run.manifest or {})
                manifest["review_gate"] = waiting[-1] if waiting else None
                run.manifest = manifest
                run.finished_at = None
            else:
                run.finished_at = utcnow()
            session.commit()


def execute_run(services: Services, run_id: uuid.UUID) -> None:
    """Background job: run the workflow for one Run and record the outcome."""
    _drive(services, run_id, resume=False)


def can_resume(services: Services, thread_id: str) -> bool:
    """True when the run's checkpoint has steps still to do (or waits for a reviewer)."""
    state = services.workflow.get_state(_config(thread_id))
    return bool(state.next)


def checkpoint_info(services: Services, thread_id: str) -> dict[str, Any]:
    """Where the run's thread stands: next steps, pending interrupts, checkpoint id."""
    config = _config(thread_id)
    state = services.workflow.get_state(config)
    checkpoint_id = (state.config or {}).get("configurable", {}).get("checkpoint_id")
    history = sum(1 for _ in services.workflow.get_state_history(config))
    values = state.values or {}
    return {
        "thread_id": thread_id,
        "checkpoint_id": checkpoint_id,
        "next": list(state.next or ()),
        "interrupts": pending_interrupts(services, thread_id),
        "checkpoints": history,
        "review_rounds": int(values.get("review_rounds") or 0),
        "review": values.get("review") or {},
        "durable": not isinstance(services.workflow.checkpointer, InMemorySaver),
    }


def resume_run(services: Services, run_id: uuid.UUID, decision: Any = None) -> None:
    """Background job: continue a failed or interrupted run from its last checkpoint."""
    _drive(services, run_id, resume=True, decision=decision)
