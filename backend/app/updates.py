"""Revision-only workbench updates. No open ORM sessions or appraisal data in the stream."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Callable
from time import monotonic

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from app.models import Evidence
from app.session_store import SessionStore

HEARTBEAT_SECONDS = 12
STREAM_SECONDS = 50
POLL_SECONDS = 1.0


def track_commits(factory: sessionmaker[Session], store: SessionStore) -> None:
    """Publish after durable staff changes, including work done by background workers."""
    store.query(
        "CREATE TABLE IF NOT EXISTS workspace_clock "
        "(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL)"
    )

    @event.listens_for(factory, "before_flush")
    def remember(session: Session, *_: object) -> None:
        # Loading a crop may cache a key on an Evidence row. It changes no decision.
        if (
            session.new
            or session.deleted
            or any(
                not isinstance(row, Evidence) and session.is_modified(row) for row in session.dirty
            )
        ):
            session.info["workspace_write"] = True

    @event.listens_for(factory, "after_rollback")
    def rollback(session: Session) -> None:
        if not session.in_nested_transaction():
            session.info.pop("workspace_write", None)

    @event.listens_for(factory, "after_commit")
    def publish(session: Session) -> None:
        if not session.in_nested_transaction() and session.info.pop("workspace_write", False):
            try:
                store.query(
                    "INSERT INTO workspace_clock (id,revision) VALUES(1,1) "
                    "ON CONFLICT(id) DO UPDATE SET revision=revision+1"
                )
            except sqlite3.Error:
                # The appraisal already committed. Never make a client repeat a decision.
                logging.getLogger(__name__).exception("Could not publish a workspace update")


def staff_revision(store: SessionStore) -> str:
    rows = store.query("SELECT revision FROM workspace_clock WHERE id=1")
    return rows[0][0] if rows else "0"


def stream(
    request: Request, initial: str, read: Callable[[], str | None], *, hosted: bool
) -> StreamingResponse:
    """Reconnect periodically. Every connection starts with the current version."""

    async def events() -> AsyncIterator[str]:
        start = last = monotonic()
        previous = initial
        yield f"retry: 1500\ndata: {initial}\n\n"
        while monotonic() - start < STREAM_SECONDS:
            await asyncio.sleep(4.0 if hosted else POLL_SECONDS)
            if await request.is_disconnected():
                return
            try:
                version = await run_in_threadpool(read)
            except (HTTPException, sqlite3.Error):
                return  # Let EventSource reconnect and the client fall back to polling.
            if version is None:
                yield "event: expired\ndata: signed-out\n\n"
                return
            if version != previous or monotonic() - last >= HEARTBEAT_SECONDS:
                previous, last = version, monotonic()
                yield f"data: {version}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "private, no-store"},
    )
