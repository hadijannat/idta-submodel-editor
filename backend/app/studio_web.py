# SPDX-License-Identifier: MPL-2.0
"""Serve the authenticated Studio build and only its API on one origin."""

from __future__ import annotations

import json
import logging
import os
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from pydantic import ValidationError
from starlette.datastructures import MutableHeaders
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings
from app.routers import studio
from app.studio_identity import WORKSPACE_ROLES, Keycloak, Principal

# Each new route needs an explicit policy before it becomes accessible.
POLICY = {
    ("GET", "/api/studio/templates"): WORKSPACE_ROLES,
    ("GET", "/api/studio/guides/{code}"): WORKSPACE_ROLES,
    ("GET", "/api/studio/requirements/schema"): WORKSPACE_ROLES,
    ("GET", "/api/studio/requirements/fields/{code}"): WORKSPACE_ROLES,
    ("GET", "/api/studio/catalogue"): WORKSPACE_ROLES,
    ("POST", "/api/studio/requirements/validate"): WORKSPACE_ROLES,
    ("POST", "/api/studio/requirements/issue"): {"issue"},
    ("POST", "/api/studio/inspect"): {"inspect"},
    ("POST", "/api/studio/inspect-quantities"): {"inspect"},
    ("POST", "/api/studio/review"): {"author"},
    ("POST", "/api/studio/open"): {"author"},
    ("POST", "/api/studio/part-type"): {"author"},
}
AUDIT = logging.getLogger("uvicorn.error.studio.audit")


class Admission:
    """Bound live work independently of idle browser connections.

    One event loop per worker. No await occurs while reserving or releasing
    capacity. The existing per-file and streaming limits still apply.
    """

    def __init__(self):
        self.available = 32

    @contextmanager
    def reserve(self, request: Request):
        cost = 0
        if request.method == "POST":
            raw = request.headers.get("content-length", "")
            size = int(raw) if raw.isdecimal() and len(raw) <= 9 else None
            if (
                size is None
                or size > 4 * 1024 * 1024
                or request.query_params.get("kind") == "batch"
            ):
                cost = 16
            elif size > 1024 * 1024:
                cost = 8
            elif request.url.path.endswith(
                ("/inspect", "/inspect-quantities", "/open", "/part-type")
            ):
                cost = 4
            else:
                cost = 1
        if cost > self.available:
            raise HTTPException(
                429,
                "Other reviews are in progress. Try again shortly.",
                headers={"Retry-After": "5"},
            )
        self.available -= cost
        try:
            yield
        finally:
            self.available += cost


def operation_outcome(status: int) -> str:
    if 200 <= status < 300:
        return "success"
    if status >= 500:
        return "failure"
    return {401: "identity", 403: "denied", 429: "capacity"}.get(status, "other")


class WebHeaders:
    """Apply one policy to the UI, API and errors. No request URLs or bodies in logs."""

    def __init__(self, app: ASGIApp, issuer: str, registry: CollectorRegistry):
        self.app = app
        self.duration = Histogram(
            "studio_http_request_seconds",
            "HTTP response time at the Studio worker.",
            ("route", "status"),
            buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60),
            registry=registry,
        )
        # Initialise bounded series before the first request. A newly appearing
        # error label otherwise loses its first increment in rate calculations.
        self.duration.labels("/api/studio/review", "200")
        self.operations = Counter(
            "studio_operations",
            "Outcomes for routed Studio operations, excluding session and metrics traffic.",
            ("outcome",),
            registry=registry,
        )
        for outcome in (
            "success",
            "failure",
            "capacity",
            "identity",
            "denied",
            "other",
        ):
            self.operations.labels(outcome)
        self.csp = (
            "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "font-src 'self'; img-src 'self' blob: data:; worker-src 'self' blob:; "
            f"connect-src 'self' https://{urlsplit(issuer).netloc}; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'"
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        trace = uuid4().hex
        status = 500
        sent = False

        async def secured(message: Message) -> None:
            nonlocal status, sent
            if message["type"] == "http.response.start":
                sent = True
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers.update(
                    {
                        "Content-Security-Policy": self.csp,
                        "Strict-Transport-Security": "max-age=31536000",
                        "Referrer-Policy": "no-referrer",
                        "X-Content-Type-Options": "nosniff",
                        "X-Frame-Options": "DENY",
                        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                        "Cache-Control": "no-store",
                        "X-Request-ID": trace,
                    }
                )
            await send(message)

        try:
            await self.app(scope, receive, secured)
        except ClientDisconnect:
            status = 499
        except Exception as exc:  # noqa: BLE001 - prevent payloads reaching server logs
            # Payloads, URL parameters and identity-provider error text can all
            # occur in exception messages. Log a type and correlation ID only.
            AUDIT.error(
                "%s",
                json.dumps(
                    {
                        "event": "studio.error",
                        "request": trace,
                        "type": type(exc).__name__,
                    }
                ),
            )
            if sent:
                status = 500
                raise RuntimeError("Studio response interrupted.") from None
            await JSONResponse(
                {
                    "message": "Studio could not complete this request.",
                    "request": trace,
                },
                status_code=500,
            )(scope, receive, secured)
        finally:
            elapsed = time.monotonic() - started
            # Only router templates are eligible for telemetry labels.
            route = getattr(scope.get("route"), "path", "other")
            self.duration.labels(route, str(status)).observe(elapsed)
            if (scope["method"], route) in POLICY:
                self.operations.labels(operation_outcome(status)).inc()
            if scope["path"].startswith(("/api/", "/ops/")):
                AUDIT.info(
                    "%s",
                    json.dumps(
                        {
                            "event": "studio.request",
                            "request": trace,
                            "time": int(time.time()),
                            "actor": scope.get("state", {}).get("actor"),
                            "route": route,
                            "method": scope["method"]
                            if scope["method"] in {"GET", "POST"}
                            else "other",
                            "status": status,
                            "milliseconds": round(elapsed * 1000, 1),
                        },
                        separators=(",", ":"),
                    ),
                )


def _allow(principal: Principal, accepted: set[str] | frozenset[str]) -> None:
    if principal.roles.isdisjoint(accepted):
        raise HTTPException(403, "Your account cannot perform this action.")


def create_application() -> FastAPI:
    """Uvicorn factory. A missing build or identity configuration stops startup."""
    try:
        settings = get_settings()
    except ValidationError:
        raise RuntimeError(
            "Invalid production settings. Check the Studio deployment."
        ) from None
    identity = Keycloak(settings)
    root = Path(os.environ.get("STUDIO_STATIC_DIR", "/srv/studio"))
    if (
        not (root / "index.html").is_file()
        or not (root / "studio-assets/signed-in.html").is_file()
        or not (root / ".studio-web").is_file()
    ):
        raise RuntimeError("The authenticated Studio frontend build is missing.")
    app = FastAPI(
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
    )
    registry = CollectorRegistry()
    app.add_middleware(WebHeaders, issuer=settings.oidc_issuer_url, registry=registry)

    @app.exception_handler(RequestValidationError)
    async def validation_failed(_: Request, __: RequestValidationError):
        return JSONResponse(
            {"message": "Check the request parameters."}, status_code=422
        )

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, error: HTTPException):
        return JSONResponse(
            {"message": error.detail},
            status_code=error.status_code,
            headers=error.headers,
        )

    @app.get("/health/live")
    async def live():
        return {"status": "live"}

    @app.get("/health/ready")
    async def ready():
        await identity.keys()
        return {"status": "ready"}

    @app.get("/api/session/config")
    async def configuration():
        return {
            "issuer": settings.oidc_issuer_url,
            "clientId": settings.oidc_client_id,
            "audience": settings.oidc_audience,
        }

    @app.get("/api/session")
    async def session(request: Request):
        principal = await identity.authenticate(request)
        _allow(principal, WORKSPACE_ROLES)
        return {
            "workspace": principal.workspace,
            "roles": sorted(principal.roles & WORKSPACE_ROLES),
            "expires": principal.expires,
        }

    @app.get("/ops/metrics")
    async def metrics(request: Request):
        _allow(await identity.authenticate(request, metrics=True), {"monitor"})
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    admission = Admission()

    async def authorize(request: Request):
        principal = await identity.authenticate(request)
        route = request.scope["route"].path
        roles = POLICY.get((request.method, route), set())
        if route == "/api/studio/open" and request.query_params.getlist("purpose") == [
            "request"
        ]:
            roles = WORKSPACE_ROLES
        _allow(principal, roles)
        with admission.reserve(request):
            yield

    app.include_router(studio.router, dependencies=[Depends(authorize)])

    @app.get("/")
    @app.get("/studio")
    @app.get("/studio/")
    async def index():
        return FileResponse(root / "index.html")

    for path in ("assets", "studio-assets"):
        app.mount("/" + path, StaticFiles(directory=root / path), name=path)
    return app
