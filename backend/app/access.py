"""Server-owned actors and permissions for staff and isolated evaluation sessions."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, SecretStr

from app.accounts import ACCOUNT, matches
from app.api.system import health
from app.config import Settings
from app.exercises import exercise
from app.session_store import SessionStore
from app.updates import staff_revision, stream

COOKIE = "auris_session"
ANALYST = {
    "decide_fact",
    "determine",
    "comment",
    "submit",
    "calculate_run_metrics",
}
STAFF_ANALYST = {
    "upload_document",
    "create_run",
    "reextract_document",
    "resume",
    "narrative_generate",
    "narrative_accept",
    "narrative_reject",
    "waive",
}
CHECKER = {"approve", "reject"}


@dataclass(frozen=True)
class Identity:
    actor: str
    role: Literal["analyst", "reviewer"]
    guest: bool
    evaluation: bool
    expires: int
    version: str = ""


class Guest(BaseModel):
    role: Literal["analyst", "reviewer"]


class Login(BaseModel):
    account: str = Field(min_length=2, max_length=96)
    password: SecretStr = Field(min_length=1, max_length=256)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def cookie_key(request: Request) -> str:
    token = request.cookies.get(COOKIE)
    return digest(token) if token else ""


def check_write(request: Request) -> None:
    if request.method in {"GET", "HEAD"}:
        return
    if request.headers.get("X-Auris-Request") != "1" or request.headers.get(
        "sec-fetch-site", "same-origin"
    ) not in {"same-origin", "none"}:
        raise HTTPException(403, "Use the same-origin AUris workbench.")


def identity_from(raw: str, settings: Settings) -> Identity | None:
    record = json.loads(raw)
    user = Identity(**record["user"])
    if user.guest:
        return user if settings.guest_access else None
    if user.evaluation != settings.evaluation_only:
        return None
    password = settings.staff_passwords.get(user.actor)
    if (
        not password
        or digest(password) != record["verifier"]
        or (user.actor in settings.authorized_approvers) != (user.role == "reviewer")
    ):
        return None
    return user


def install_access(app: FastAPI, settings: Settings, *, hosted: bool = False) -> Any:
    store = SessionStore(settings.session_db, hosted)
    app.state.sessions = store
    router = APIRouter(prefix="/api/session", dependencies=[Depends(check_write)])

    def version_for(key: str, user: Identity, revision: str) -> str:
        # The tab can detect session rotation without seeing the cookie or its database key.
        stamp = revision if user.evaluation else staff_revision(store)
        return f"{digest(key)[:16]}:{stamp}"

    def lookup(key: str) -> Identity | None:
        row = store.read(key) if key else None
        user = identity_from(row[0], settings) if row else None
        if not user or not row:
            return None
        return replace(user, version=version_for(key, user, row[1]))

    @router.get("/version")
    def version(request: Request) -> dict[str, str]:
        user = lookup(cookie_key(request))
        if not user:
            raise HTTPException(401, "Session expired.")
        return {"version": user.version}

    @router.get("/events")
    def updates(request: Request) -> StreamingResponse:
        key = cookie_key(request)

        def read() -> str | None:
            user = lookup(key)
            return user.version if user else None

        initial = read()
        if not initial:
            raise HTTPException(401, "Session expired.")
        return stream(request, initial, read, hosted=hosted)

    def issue(request: Request, response: Response, user: Identity) -> Identity:
        token = secrets.token_urlsafe(32)
        record = {
            "user": asdict(user),
            "verifier": digest(settings.staff_passwords.get(user.actor, "")),
        }
        old = cookie_key(request)
        if old:
            store.delete(old)
        store.create(digest(token), json.dumps(record), user.expires)
        response.set_cookie(
            COOKIE,
            token,
            max_age=user.expires - int(time.time()),
            httponly=True,
            secure=hosted or settings.env == "production" or request.url.scheme == "https",
            samesite="strict",
            path="/",
        )
        return replace(user, version=version_for(digest(token), user, "0"))

    @router.get("")
    def current(request: Request) -> dict[str, Any]:
        store.check_configuration()
        return {
            "user": lookup(cookie_key(request)),
            "guest_access": settings.guest_access,
            "staff_login": bool(settings.staff_passwords),
        }

    @router.post("/guest")
    def guest(body: Guest, request: Request, response: Response) -> Identity:
        if not settings.guest_access:
            raise HTTPException(403, "Guest access is disabled.")
        ip = request.client.host if request.client else "unknown"
        if hosted:
            ip = request.headers.get("x-real-ip", ip)
        store.limit(digest("guest:" + ip), 100)
        actor = f"Guest {body.role} {secrets.token_hex(6)}"
        return issue(
            request, response, Identity(actor, body.role, True, True, int(time.time()) + 7200)
        )

    @router.post("/login")
    def login(body: Login, request: Request, response: Response) -> Identity:
        name = body.account.strip().lower()
        ip = request.client.host if request.client else "unknown"
        if hosted:
            ip = request.headers.get("x-real-ip", ip)
        store.limit(digest("login:" + ip), 30)
        store.limit(digest("account:" + name), 8)
        encoded = settings.staff_passwords.get(name, "")
        if not matches(body.password.get_secret_value(), encoded) or not ACCOUNT.fullmatch(name):
            raise HTTPException(401, "Incorrect account or password.")
        return issue(
            request,
            response,
            Identity(
                name,
                "reviewer" if name in settings.authorized_approvers else "analyst",
                False,
                settings.evaluation_only,
                int(time.time()) + 28800,
            ),
        )

    @router.post("/logout", status_code=204)
    def logout(request: Request, response: Response) -> None:
        key = cookie_key(request)
        if key:
            store.delete(key)
        response.delete_cookie(COOKIE, path="/")

    app.include_router(router)

    def require_session(request: Request) -> Iterator[None]:
        if request.scope["endpoint"] is health and not settings.evaluation_only:
            yield
            return
        check_write(request)
        key = cookie_key(request)
        action = request.scope["endpoint"].__name__
        row = store.read(key, with_copy=True) if key else None
        user = identity_from(row[0], settings) if row else None
        if not user or not row:
            raise HTTPException(401, "Sign in or start an exercise to continue.")
        reviewer = user.role == "reviewer"
        if request.method not in {"GET", "HEAD"}:
            allowed = CHECKER if reviewer else ANALYST
            if not user.evaluation:
                allowed = allowed | ({"release"} if reviewer else STAFF_ANALYST)
            if action not in allowed:
                raise HTTPException(403, "This action is not permitted for this session.")
        request.state.actor = user.actor
        if user.evaluation:
            if action in {"released_package", "checkpoint"}:
                raise HTTPException(403, "This action is unavailable in an exercise.")
            with exercise(request, store, key, row[1], row[2], user.actor, reviewer):
                yield
        else:
            yield

    return Depends(require_session, scope="function")
