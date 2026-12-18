"""FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.services import Services


def get_services(request: Request) -> Services:
    if hasattr(request.state, "workspace"):
        scoped: Services = request.state.workspace
        return scoped
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(get_services)]


def get_db(request: Request, services: ServicesDep) -> Iterator[Session]:
    with services.session_factory() as session:
        session.info["exercise"] = hasattr(request.state, "workspace")
        session.info["actor"] = getattr(request.state, "actor", None)
        session.info["fixture"] = getattr(request.app.state, "fixture", False)
        yield session


DbSession = Annotated[Session, Depends(get_db, scope="function")]


def actor_for(session: Session, claimed: str | None) -> str:
    """The optional client value is only a stale-tab check, never a credential."""
    if session.info.get("fixture"):
        return claimed or ""
    actor = session.info.get("actor")
    if not isinstance(actor, str) or (claimed and actor != claimed):
        raise HTTPException(403, "Reviewer identity changed. Reload before submitting.")
    return actor
