"""Opaque, expiring sessions. A private snapshot per exercise, never a client-side database."""

from __future__ import annotations

import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import httpx
from fastapi import HTTPException

_SCHEMA = """CREATE TABLE IF NOT EXISTS auris_sessions (
 key TEXT PRIMARY KEY, identity TEXT NOT NULL, expires INTEGER NOT NULL,
 revision INTEGER DEFAULT 0, snapshot TEXT DEFAULT '')"""


class SessionStore:
    """Local SQLite or the same parameterized SQL over Turso's HTTP pipeline."""

    def __init__(self, path: Path, hosted: bool = False) -> None:
        self.path = path
        self.hosted = hosted
        self.ready = False

    def check_configuration(self) -> None:
        if self.hosted and (
            not os.environ.get("TURSO_AUTH_TOKEN")
            or not os.environ.get("TURSO_DATABASE_URL", "").startswith(("libsql://", "https://"))
        ):
            raise HTTPException(503, "Evaluation storage is not configured.")

    def query(self, sql: str, *params: str) -> list[list[str]]:
        if not self.hosted:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                if not self.ready:
                    db.execute(_SCHEMA)
                    self.ready = True
                return [[str(value) for value in row] for row in db.execute(sql, params)]
        self.check_configuration()
        url = os.environ["TURSO_DATABASE_URL"].replace("libsql://", "https://")
        token = os.environ["TURSO_AUTH_TOKEN"]
        statements = [] if self.ready else [{"type": "execute", "stmt": {"sql": _SCHEMA}}]
        statements.extend(
            [
                {
                    "type": "execute",
                    "stmt": {"sql": sql, "args": [{"type": "text", "value": p} for p in params]},
                },
                {"type": "close"},
            ]
        )
        try:
            response = httpx.post(
                url.rstrip("/") + "/v2/pipeline",
                headers={"Authorization": "Bearer " + token},
                json={"requests": statements},
                timeout=12,
            )
            entries = response.raise_for_status().json()["results"]
            rows = entries[-2]["response"]["result"]["rows"]
            self.ready = True
            return [[str(col["value"]) for col in row] for row in rows]
        except (httpx.HTTPError, KeyError, ValueError, IndexError) as exc:
            raise HTTPException(503, "Evaluation storage is temporarily unavailable.") from exc

    def create(self, key: str, identity: str, expires: int) -> None:
        self.query("DELETE FROM auris_sessions WHERE expires<=unixepoch()")
        self.query(
            "INSERT INTO auris_sessions(key,identity,expires) VALUES(?,?,?)",
            key,
            identity,
            str(expires),
        )

    def read(self, key: str, with_copy: bool = False) -> list[str] | None:
        projection = "identity,revision,snapshot" if with_copy else "identity,revision"
        rows = self.query(
            f"SELECT {projection} FROM auris_sessions WHERE key=? AND expires>unixepoch()", key
        )
        return rows[0] if rows else None

    def save(self, key: str, revision: str, payload: str) -> None:
        if int(revision) >= 100 or len(payload) > 1_500_000:
            raise HTTPException(
                409, "This exercise is full. Download the audit and start a fresh copy."
            )
        if not self.query(
            "UPDATE auris_sessions SET snapshot=?,revision=revision+1 "
            "WHERE key=? AND revision=? AND expires>unixepoch() RETURNING revision",
            payload,
            key,
            revision,
        ):
            raise HTTPException(
                409, "This exercise changed in another tab. Refresh and review the latest decision."
            )

    def delete(self, key: str) -> None:
        self.query("DELETE FROM auris_sessions WHERE key=?", key)

    def limit(self, key: str, count: int) -> None:
        bucket = int(time.time()) // 300
        rows = self.query(
            """INSERT INTO auris_sessions(key,identity,expires,revision) VALUES(?,'',?,1)
            ON CONFLICT(key) DO UPDATE SET revision=revision+1 RETURNING revision""",
            f"attempt:{bucket}:{key}",
            str((bucket + 1) * 300),
        )
        if int(rows[0][0]) > count:
            raise HTTPException(429, "Too many attempts. Try again in five minutes.")
