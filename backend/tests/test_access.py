"""End-to-end access checks through the real auth dependency and both synthetic cases."""

import gzip
import sqlite3
import time
from contextlib import closing
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import updates
from app.access import COOKIE
from app.accounts import password_hash
from app.config import Settings
from app.exercises import DATA
from app.main import create_app
from app.session_store import SessionStore
from app.web import evaluation_app
from tests.conftest import HEADERS

GUEST = "/api/session/guest"
LOGIN = "/api/session/login"


@pytest.fixture
def exercise_settings(settings: Settings, tmp_path: Path) -> Settings:
    settings.session_db = tmp_path / "sessions.db"
    settings.guest_access = True
    settings.staff_passwords = {}
    settings.authorized_approvers = []
    return settings


def open_case(client: TestClient, role: str) -> tuple[str, str]:
    response = client.post(GUEST, json={"role": role})
    assert response.status_code == 200, response.text
    user = response.json()
    assert user["evaluation"] and user["guest"] and user["role"] == role
    assert client.get("/api/session").json()["user"] == user
    runs = client.get("/api/runs").json()
    assert len(runs) == 1 and len(runs[0]["document_ids"]) == 7
    return "/api/runs/" + runs[0]["id"], user["actor"]


def version(c: TestClient, root: str) -> str:
    value: str = c.get(root + "/signoff").json()["decision_version"]
    return value


def test_sessions_are_private_revocable_and_same_origin(exercise_settings: Settings) -> None:
    app = evaluation_app(settings=exercise_settings)
    with TestClient(app) as c:
        assert c.get("/api/documents").status_code == 401
        assert c.post(GUEST, json={"role": "reviewer"}).status_code == 403
        c.headers.update(HEADERS)
        cross = c.post(GUEST, json={"role": "analyst"}, headers={"Sec-Fetch-Site": "cross-site"})
        assert cross.status_code == 403
        assert c.post(GUEST, json={"role": "admin"}).status_code == 422
        analyst, _ = open_case(c, "analyst")
        old = c.cookies[COOKIE]
        reviewer, _ = open_case(c, "reviewer")
        assert c.get(analyst).status_code == 404
        assert c.get(reviewer).headers["cache-control"] == "private, no-store"
        assert c.post("/api/runs", json={"document_ids": []}).status_code == 403
        assert c.post("/api/documents").status_code == 403
        assert c.get(reviewer + "/checkpoint").status_code == 403
        current = c.cookies[COOKIE]
        assert old != current
        assert c.post("/api/session/logout").status_code == 204
        for token in (old, current):
            c.cookies.set(COOKIE, token)
            assert c.get("/api/runs").status_code == 401
            c.cookies.clear()


def test_analyst_corrects_verifies_and_submits(exercise_settings: Settings) -> None:
    with TestClient(evaluation_app(settings=exercise_settings), headers=HEADERS) as c:
        root, actor = open_case(c, "analyst")
        why = {"actor": actor, "rationale": "Checked against the cited allocation letter"}
        assert c.post(root + "/signoff/submit", json=why).status_code == 409
        queue = c.get(root + "/review/queue").json()
        assert len(queue["gates"]) == 2
        item = queue["items"][0]["exception"]
        comparison = c.get(root + "/review/exceptions/" + item["id"]).json()
        fact = comparison["current"][0]
        assert Decimal(fact["value_decimal"]) == 150
        crop = c.get("/api/evidence/" + fact["evidence_id"] + "/crop")
        assert crop.content.startswith(b"\x89PNG")
        decision = dict(why, field_id=fact["id"], exception_id=item["id"], action="correct")
        url = root + "/review/facts"
        assert c.post(url, json=dict(decision, action="confirm")).status_code == 422
        decision["candidate_id"] = comparison["candidates"][0]["id"]
        assert c.post(url, json=dict(decision, actor="checker")).status_code == 403
        correction = c.post(url, json=decision)
        assert correction.status_code == 201, correction.text
        assert Decimal(correction.json()["field"]["value_decimal"]) == 105
        assert correction.json()["propagation"]
        allocations = [
            row["exact_value"]
            for row in c.get(root + "/metrics").json()
            if row["metric_key"] == "anchor.allocation_crore" and row["status"] == "computed"
        ]
        assert allocations == ["3.15"]
        assert c.post(root + "/calculations").status_code == 200
        rule = dict(why, outcome="conditional", rationale="Verify the stable outlook at closing")
        assert c.post(root + "/review/policies/R01", json=rule).status_code == 200
        assert not c.get(root + "/review/queue").json()["gates"]
        why["expected_version"] = version(c, root)
        result = c.post(root + "/signoff/submit", json=why)
        assert result.status_code == 200, result.text
        assert result.json()["maker"]["actor"] == actor
        assert c.get("/api/runs").json()[0]["review_stage"] == "submitted"
        assert c.post(root + "/signoff/submit", json=why).status_code == 409
        assert c.post(root + "/signoff/approve", json=why).status_code == 403
        assert c.post(root + "/signoff/reject", json=why).status_code == 403
        assert c.post(root + "/release", json=why).status_code == 403
        for kind in ("ipo-working.xlsx", "ic-note.docx", "ic-note.pdf", "audit.zip"):
            draft = c.get(root + "/exports/" + kind)
            assert draft.status_code == 200 and draft.content.startswith((b"PK", b"%PDF"))
            if kind == "audit.zip":
                with ZipFile(BytesIO(draft.content)) as archive:
                    log = archive.read("review-events.json")
                    assert actor.encode() in log and why["rationale"].encode() in log
        events = c.get(root + "/review/events").json()
        assert events[-1]["actor"] == actor and events[-1]["action"] == "submit"


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_reviewer_only_decides_own_copy(exercise_settings: Settings, action: str) -> None:
    app = evaluation_app(settings=exercise_settings)
    with TestClient(app, headers=HEADERS) as c, TestClient(app, headers=HEADERS) as other:
        root, actor = open_case(c, "reviewer")
        _, someone = open_case(other, "reviewer")
        assert actor != someone
        why = {"actor": actor, "rationale": "The rating requirement needs confirmation"}
        why["expected_version"] = version(c, root)
        url = root + "/signoff/" + action
        assert c.post(root + "/signoff/submit", json=why).status_code == 403
        assert c.post(root + "/calculations").status_code == 403
        assert c.post(root + "/review/facts", json=why).status_code == 403
        assert c.post(url, json=dict(why, actor=someone)).status_code == 403
        assert c.post(url, json=dict(why, rationale="  ")).status_code == 422
        result = c.post(url, json=why)
        assert result.status_code == 200, result.text
        status = c.get(root + "/signoff").json()
        assert status["approval_valid"] == (action == "approve")
        assert bool(status["maker"]) == (action == "approve")
        assert not status["can_release"]
        assert c.post(root + "/signoff/reject", json=why).status_code == 409
        assert c.post(root + "/release", json=why).status_code == 403
        assert c.get(root + "/exports/release.zip").status_code == 403
        events = c.get(root + "/review/events").json()
        assert events[-1]["action"] == action and events[-1]["actor"] == actor
        assert events[-1]["rationale"] == why["rationale"]
        assert c.get("/api/runs").json()[0]["review_stage"] == (
            "approved" if action == "approve" else "rejected"
        )
        assert other.get("/api/runs").json()[0]["review_stage"] == "submitted"
        pristine = other.get(root + "/signoff").json()
        assert pristine["maker"] and not pristine["approval_valid"]
        assert len(pristine["history"]) == 1


def test_staff_on_shared_database(exercise_settings: Settings, tmp_path: Path) -> None:
    s = exercise_settings
    s.guest_access = False
    s.authorized_approvers = ["checker"]
    s.staff_passwords = {a: password_hash(a + " temporary password") for a in ("maker", "checker")}
    db = tmp_path / "shared.db"
    db.write_bytes(gzip.decompress((DATA / "reviewer.sqlite.gz").read_bytes()))
    s.database_url = f"sqlite:///{db}"
    with TestClient(create_app(s, ocr_engine=None), headers=HEADERS) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/runs").status_code == 401
        assert c.post(GUEST, json={"role": "reviewer"}).status_code == 403
        credentials = {"account": "maker", "password": "maker temporary password"}
        assert c.post(LOGIN, json=dict(credentials, password="wrong")).status_code == 401
        assert c.post(LOGIN, json=dict(credentials, role="reviewer")).json()["role"] == "analyst"
        root = "/api/runs/" + c.get("/api/runs").json()[0]["id"]
        why = {"actor": "maker", "rationale": "All conditions are documented"}
        why["expected_version"] = version(c, root)
        assert c.post(root + "/signoff/submit", json=dict(why, actor="fake")).status_code == 403
        assert c.post(root + "/signoff/submit", json=why).status_code == 200
        assert c.post(root + "/signoff/approve", json=dict(why, actor="checker")).status_code == 403
        login = c.post(LOGIN, json={"account": "checker", "password": "checker temporary password"})
        assert (
            "HttpOnly" in login.headers["set-cookie"]
            and "SameSite=strict" in login.headers["set-cookie"]
        )
        assert login.json()["role"] == "reviewer" and not login.json()["evaluation"]
        assert c.post(root + "/signoff/approve", json=why).status_code == 403
        # The sample submission and its replacement have the same content hash.
        stale = c.post(root + "/signoff/approve", json=dict(why, actor="checker"))
        assert stale.status_code == 409 and "changed" in stale.json()["detail"]
        why["expected_version"] = version(c, root)
        status = c.post(root + "/signoff/approve", json=dict(why, actor="checker")).json()
        assert status["maker"]["actor"] == "maker"
        assert status["checker"]["actor"] == "checker"
        assert status["approval_valid"]
        s.authorized_approvers.clear()
        assert c.get(root).status_code == 401
        s.staff_passwords.clear()
        assert c.get("/api/session").json()["user"] is None


def test_expiry_rate_limit_and_concurrent_updates(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "cookies.db")
    store.create("old", "{}", int(time.time()) - 1)
    assert store.read("old") is None
    store.create("new", "{}", int(time.time()) + 600)
    store.save("new", "0", "a")
    with pytest.raises(HTTPException) as conflict:
        store.save("new", "0", "b")
    assert conflict.value.status_code == 409
    assert store.read("new", with_copy=True) == ["{}", "1", "a"]
    store.limit("user", 1)
    with pytest.raises(HTTPException) as limit:
        store.limit("user", 1)
    assert limit.value.status_code == 429


def test_hosted_app_persists_only_exercises(
    exercise_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Exercise the HTTP pipeline wire format against a disposable SQLite store."""
    for key in ("TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    exercise_settings.staff_passwords = {"sam": password_hash("a temporary secret")}
    exercise_settings.authorized_approvers = ["sam"]
    exercise_settings.env = "production"

    def pipeline(
        url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int
    ) -> httpx.Response:
        assert url == "https://test.invalid/v2/pipeline"
        assert headers["Authorization"] == "Bearer temporary"
        results = []
        with closing(sqlite3.connect(tmp_path / "remote.db")) as db, db:
            for request in json["requests"]:
                if request["type"] == "close":
                    results.append({"type": "ok", "response": {"type": "close"}})
                    continue
                stmt = request["stmt"]
                rows = db.execute(stmt["sql"], [p["value"] for p in stmt.get("args", [])])
                result = [[{"type": "text", "value": str(v)} for v in row] for row in rows]
                results.append(
                    {"type": "ok", "response": {"type": "execute", "result": {"rows": result}}}
                )
        return httpx.Response(200, json={"results": results}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", pipeline)
    app = evaluation_app(settings=exercise_settings, hosted=True)
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as c:
        assert c.get("/api/session").status_code == 503
        monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://test.invalid")
        monkeypatch.setenv("TURSO_AUTH_TOKEN", "temporary")
        response = c.post(LOGIN, json={"account": "sam", "password": "a temporary secret"})
        assert "Secure" in response.headers["set-cookie"]
        assert response.json()["evaluation"] and not response.json()["guest"]
        assert response.json()["role"] == "reviewer"
        root = "/api/runs/" + c.get("/api/runs").json()[0]["id"]
        why = {"actor": "sam", "rationale": "Checked the note and conditions."}
        why["expected_version"] = version(c, root)
        assert c.post(root + "/signoff/approve", json=why).status_code == 200
        assert c.post(root + "/release", json=why).status_code == 403
        token = c.cookies[COOKIE]
    app = evaluation_app(settings=exercise_settings, hosted=True)
    with TestClient(app, headers=HEADERS, base_url="https://testserver") as new:
        new.cookies.set(COOKIE, token)
        assert new.get(root + "/signoff").json()["checker"]["actor"] == "sam"
    assert not exercise_settings.session_db.exists()


def test_stream_auth_isolation_and_reconnect(
    exercise_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bound the TestClient stream to its initial frame, then reconnect after a commit.
    monkeypatch.setattr(updates, "STREAM_SECONDS", 0)
    app = evaluation_app(settings=exercise_settings)
    with TestClient(app, headers=HEADERS) as c, TestClient(app, headers=HEADERS) as peer:
        stream_url = "/api/session/events"
        poll_url = "/api/session/version"
        assert c.get(stream_url).status_code == c.get(poll_url).status_code == 401
        root, actor = open_case(c, "reviewer")
        open_case(peer, "reviewer")
        peer_initial = peer.get(poll_url).json()
        first = c.get(stream_url)
        initial = c.get(poll_url).json()["version"]
        assert first.headers["content-type"].startswith("text/event-stream")
        assert first.headers["x-accel-buffering"] == "no"
        assert "no-store" in first.headers["cache-control"]
        assert first.text == f"retry: 1500\ndata: {initial}\n\n"
        assert actor not in first.text and c.cookies[COOKIE] not in first.text
        body = {"actor": actor, "rationale": "Checked the rating."}
        assert c.post(root + "/signoff/approve", json=body).status_code == 409
        assert c.get(poll_url).json()["version"] == initial
        body["expected_version"] = version(c, root)
        assert c.post(root + "/signoff/approve", json=body).status_code == 200
        next_frame = c.get(stream_url)
        new_version = c.get(poll_url).json()["version"]
        assert new_version != initial and new_version in next_frame.text
        assert peer.get(poll_url).json() == peer_initial
        assert c.post("/api/session/logout").status_code == 204
        assert c.get(stream_url).status_code == c.get(poll_url).status_code == 401


def test_staff_clock_publishes_commits_only(exercise_settings: Settings, tmp_path: Path) -> None:
    from app.models import Run

    db = tmp_path / "shared.db"
    db.write_bytes(gzip.decompress((DATA / "reviewer.sqlite.gz").read_bytes()))
    exercise_settings.database_url = f"sqlite:///{db}"
    exercise_settings.staff_passwords = {"maker": password_hash("a temporary secret")}
    app = create_app(exercise_settings, ocr_engine=None)
    with TestClient(app, headers=HEADERS) as c:
        result = c.post(LOGIN, json={"account": "maker", "password": "a temporary secret"})
        initial = result.json()["version"]
        with app.state.services.session_factory() as session:
            run = session.query(Run).one()
            run.error = "not persisted"
            session.flush()
            session.rollback()
            assert c.get("/api/session/version").json()["version"] == initial
            run.error = "workflow stopped"
            session.commit()
        assert c.get("/api/session/version").json()["version"] != initial
        # Independent worker processes sharing the local session DB see the same commit.
        assert updates.staff_revision(SessionStore(exercise_settings.session_db)) == "1"
