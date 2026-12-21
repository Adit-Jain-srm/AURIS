"""Mount the same protected routes in the local app and synthetic-only function."""

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint

from app.access import install_access
from app.api import (
    compare,
    documents,
    evidence,
    exports,
    facts,
    metrics,
    narrative,
    red_flags,
    review,
    runs,
    system,
)
from app.config import Settings


async def private_response(request: Request, call_next: RequestResponseEndpoint) -> Response:
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


async def validation_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)
    if request.url.path.startswith("/api/session"):
        return JSONResponse({"detail": "Invalid sign-in request."}, status_code=422)
    return await request_validation_exception_handler(request, exc)


def register(
    app: FastAPI, settings: Settings, *, fixture: bool = False, hosted: bool = False
) -> None:
    if fixture and settings.env != "test":
        raise ValueError("Fixture mode is only available for tests")
    app.state.fixture = fixture
    guards = [] if fixture else [install_access(app, settings, hosted=hosted)]
    if not fixture:
        app.middleware("http")(private_response)
        app.add_exception_handler(RequestValidationError, validation_error)
    for router in (
        system.router,
        documents.router,
        evidence.router,
        runs.router,
        facts.router,
        metrics.router,
        review.router,
        exports.router,
        narrative.router,
        compare.router,
        red_flags.router,
    ):
        app.include_router(router, dependencies=guards)


def evaluation_app(*, hosted: bool = False, settings: Settings | None = None) -> FastAPI:
    config = settings or Settings(_env_file=None)
    config = config.model_copy(update={"evaluation_only": True})
    app = FastAPI(title="AUris evaluation", docs_url=None, redoc_url=None, openapi_url=None)
    register(app, config, hosted=hosted)
    return app
