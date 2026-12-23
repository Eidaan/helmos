"""FastAPI application factory."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from .. import (
    __version__,
    bootstrap,
    models_all,  # noqa: F401  (register every table)
)
from ..agents import AGENTS  # noqa: F401  (register agents and their commands)
from ..config import get_settings
from ..kernel.errors import HelmosError
from ..modules import conn, gl, gst, hr, inv, mfg, o2c, org, p2p, proj, setup  # noqa: F401  (register commands)
from .auth import router as auth_router
from .cron import router as cron_router
from .deps import HelmosJSON
from .routes import router

log = logging.getLogger("helmos.api")


def create_app() -> FastAPI:
    s = get_settings()
    s.assert_safe_for_production()
    app = FastAPI(
        title="Helmos",
        version=__version__,
        description="Governance-first, agent-native ERP. Every write is a typed command.",
        default_response_class=HelmosJSON,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Content-Disposition"],
    )

    if s.preview_without_database:

        @app.middleware("http")
        async def _bare_preview(request: Request, call_next):  # type: ignore[no-untyped-def]
            # A branch build on Vercel. It must not reach the live database, so it answers nothing
            # but the health check.
            if request.url.path == "/api/health":
                return await call_next(request)
            return HelmosJSON(
                {
                    "error": "preview",
                    "message": "this is a preview build without a database; open the live site instead",
                },
                status_code=503,
            )

    elif s.auto_bootstrap:

        @app.middleware("http")
        async def _bootstrap(request: Request, call_next):  # type: ignore[no-untyped-def]
            # The first request in a process migrates and seeds; the rest wait for it.
            try:
                await run_in_threadpool(bootstrap.ensure)
            except Exception:
                log.exception("bootstrap failed; the next request will try again")
                return HelmosJSON(
                    {"error": "starting", "message": "the service is starting up; try again in a moment"},
                    status_code=503,
                )
            return await call_next(request)

    @app.exception_handler(HelmosError)
    def _domain(_: Request, exc: HelmosError) -> HelmosJSON:
        return HelmosJSON({"error": exc.code, "message": exc.message, "details": exc.details}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    def _validation(_: Request, exc: RequestValidationError) -> HelmosJSON:
        return HelmosJSON(
            {"error": "invalid_input", "message": "the request is not valid", "details": {"errors": exc.errors()}},
            status_code=422,
        )

    @app.exception_handler(Exception)
    def _crash(_: Request, exc: Exception) -> HelmosJSON:
        log.exception("unhandled error")
        return HelmosJSON({"error": "internal", "message": "something went wrong on our side"}, status_code=500)

    app.include_router(router, prefix="/api")
    app.include_router(auth_router, prefix="/api")
    app.include_router(cron_router, prefix="/api")
    return app


app = create_app()
