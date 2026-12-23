"""FastAPI application factory."""

from __future__ import annotations

import logging
import re
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from .. import (
    __version__,
    bootstrap,
    logs,
    models_all,  # noqa: F401  (register every table)
    ops,
    tasks,  # noqa: F401  (register background jobs)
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
_RID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
API_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-site",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
}
HSTS = "max-age=31536000"


class Versioned:
    """``/api/v1/...`` is the same API as ``/api/...``. Scripts and integrations use the versioned
    address, which keeps its shape; the web app, released together with the API, uses the short one."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/api/v1/"):
            path = "/api/" + scope["path"].removeprefix("/api/v1/")
            scope = {**scope, "path": path, "raw_path": path.encode()}
        await self.app(scope, receive, send)


def create_app() -> FastAPI:
    s = get_settings()
    s.assert_safe_for_production()
    if s.deployed:
        logs.configure()
    app = FastAPI(
        title="Helmos",
        version=__version__,
        description="Governance-first, agent-native ERP. Every write is a typed command.",
        default_response_class=HelmosJSON,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        # Cookies from the listed origins only; a wildcard origin never gets them.
        allow_credentials="*" not in s.cors_origins,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Helmos-Client", "Idempotency-Key"],
        expose_headers=["Content-Disposition", "X-Request-ID"],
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

    @app.middleware("http")
    async def _request(request: Request, call_next):  # type: ignore[no-untyped-def]
        """Outermost: gives the request an id, writes one line about it and adds safe headers."""
        given = request.headers.get("x-request-id", "")
        rid = given if _RID.match(given) else uuid.uuid4().hex[:16]
        token = logs.request_id.set(rid)
        request.state.request_id = rid
        started = time.perf_counter()
        status = 500
        try:
            resp = await call_next(request)
            status = resp.status_code
        except Exception as exc:
            # call_next raises what the crash handler could not answer
            log.exception("unhandled error")
            await run_in_threadpool(ops.record_error, exc, where=_route(request), request_id=rid)
            resp = _oops(rid)
        finally:
            route = _route(request)
            if route not in ("/api/health", "/api/ready"):
                ms = int((time.perf_counter() - started) * 1000)
                extra = {"method": request.method, "path": route, "status": status, "ms": ms}
                log.info("request", extra=extra)
            logs.request_id.reset(token)
        resp.headers["X-Request-ID"] = rid
        if request.url.path.startswith("/api/"):
            for k, v in API_HEADERS.items():
                resp.headers.setdefault(k, v)
            if s.https:
                resp.headers.setdefault("Strict-Transport-Security", HSTS)
        return resp

    @app.exception_handler(HelmosError)
    def _domain(_: Request, exc: HelmosError) -> HelmosJSON:
        return HelmosJSON({"error": exc.code, "message": exc.message, "details": exc.details}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    def _validation(_: Request, exc: RequestValidationError) -> HelmosJSON:
        return HelmosJSON(
            {"error": "invalid_input", "message": "the request is not valid", "details": {"errors": exc.errors()}},
            status_code=422,
        )

    app.include_router(router, prefix="/api")
    app.include_router(auth_router, prefix="/api")
    app.include_router(cron_router, prefix="/api")
    app.add_middleware(Versioned)
    return app


def _route(request: Request) -> str:
    """The route's pattern (``/api/customers/{id}``), never the address itself: that can hold names."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return "/api" + path.removeprefix("/api") if path else "(no route)"


def _oops(rid: str) -> HelmosJSON:
    msg = f"something went wrong on our side; if it happens again, quote {rid} when you report it"
    return HelmosJSON({"error": "internal", "message": msg, "details": {"request_id": rid}}, status_code=500)


app = create_app()
