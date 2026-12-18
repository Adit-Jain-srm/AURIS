"""Long-lived application services, built once at startup."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.storage import ObjectStore

if TYPE_CHECKING:
    from app.ingestion.ocr import OcrEngine


@dataclass
class Services:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    store: ObjectStore
    ocr_engine: OcrEngine | None
    workflow: Any = None  # compiled LangGraph graph
    # The Vision-LLM fallback hook. See app.extraction.fallback (None: not even recorded).
    fallback: Any = None
    cleanups: list[Callable[[], None]] = field(default_factory=list)

    def close(self) -> None:
        for cleanup in reversed(self.cleanups):
            cleanup()
        self.engine.dispose()
