"""FastAPI application factory.

uvicorn app.main:app --reload
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.config import Settings, get_settings
from app.db import make_engine, make_session_factory, upgrade_database
from app.extraction.fallback import build_fallback
from app.ingestion.ocr import OcrEngine, load_ocr_engine
from app.services import Services
from app.storage import build_store
from app.updates import track_commits
from app.web import register
from app.workflow.graph import build_checkpointer, build_workflow

_UNSET = object()


def build_services(settings: Settings, ocr_engine: OcrEngine | object | None = _UNSET) -> Services:
    upgrade_database(settings.database_url)
    engine = make_engine(settings.database_url)
    services: Services | None = None
    try:
        services = Services(
            settings=settings,
            engine=engine,
            session_factory=make_session_factory(engine),
            store=build_store(settings),
            ocr_engine=(
                load_ocr_engine(settings.ocr_engine, settings.ocr_lang)
                if ocr_engine is _UNSET
                else ocr_engine  # type: ignore[arg-type]
            ),
            # Always installed: with no provider it only records which fields it would have asked.
            fallback=build_fallback(settings),
        )
        checkpointer, close_checkpointer = build_checkpointer(settings)
        services.cleanups.append(close_checkpointer)
        services.workflow = build_workflow(services, checkpointer)
        return services
    except BaseException as initialization_error:
        cleanup_errors: list[BaseException] = []
        if services is not None:
            for cleanup in reversed(services.cleanups):
                try:
                    cleanup()
                except BaseException as callback_failure:
                    cleanup_errors.append(callback_failure)
        try:
            engine.dispose()
        except BaseException as engine_disposal_failure:
            cleanup_errors.append(engine_disposal_failure)
        for recorded_cleanup_error in cleanup_errors:
            initialization_error.add_note(
                f"Startup resource cleanup failed: {recorded_cleanup_error}"
            )
        raise


def create_app(
    settings: Settings | None = None,
    ocr_engine: OcrEngine | object | None = _UNSET,
    *,
    fixture: bool = False,
) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.services = build_services(settings, ocr_engine)
        try:
            if not fixture and not settings.evaluation_only:
                track_commits(app.state.services.session_factory, app.state.sessions)
            yield
        finally:
            app.state.services.close()

    app = FastAPI(
        title="AURIS API",
        version=__version__,
        description="Evidence-first IPO appraisal workbench. AI extracts. Code calculates. "
        "Humans approve.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register(app, settings, fixture=fixture)
    return app


def create_fixture_app(
    settings: Settings, ocr_engine: OcrEngine | object | None = _UNSET
) -> FastAPI:
    """Internal test clients and the offline packet generator only."""
    if settings.env != "test":
        raise ValueError("Fixture access requires test settings")
    return create_app(settings, ocr_engine, fixture=True)


app = create_app()
