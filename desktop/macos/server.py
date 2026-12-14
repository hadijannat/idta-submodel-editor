"""Private loopback companion for Supplier Studio on macOS.

The app launches this executable with a per-process credential. It serves only
the packaged workspace and its stateless endpoints, without the full web API.
"""

from __future__ import annotations

import asyncio
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.errors import APIError
from app.routers.studio import router
from app.services.studio.models import catalogue

HOST = "127.0.0.1"
PORT = 49174
ORIGIN = f"http://{HOST}:{PORT}"


def application(root: Path, token: str, parent: int) -> FastAPI:
    if len(token) < 40 or not (root / "index.html").is_file():
        raise RuntimeError("Start this service from Supplier Studio.")

    async def watch_parent():
        while os.getppid() == parent:
            await asyncio.sleep(2)
        # No persistent data or background jobs live in this helper.
        os._exit(0)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        catalogue()
        task = asyncio.create_task(watch_parent())
        try:
            yield
        finally:
            task.cancel()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if (
            request.headers.get("host") != f"{HOST}:{PORT}"
            or request.headers.get("origin", ORIGIN) != ORIGIN
        ):
            return Response(status_code=403)
        initial = request.url.path == "/studio" and request.method == "GET"
        authorization = request.headers.get("x-studio-session", "") if initial else ""
        bootstrap = bool(authorization) and secrets.compare_digest(
            authorization.encode(), token.encode()
        )
        if not bootstrap and not secrets.compare_digest(
            request.cookies.get("studio_session", "").encode(), token.encode()
        ):
            return Response(status_code=403)
        response = await call_next(request)
        if bootstrap:
            response.set_cookie(
                "studio_session", token, httponly=True, samesite="strict"
            )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; connect-src 'self'; script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; "
            "object-src 'none'; frame-src 'none'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'none'"
        )
        return response

    @app.exception_handler(APIError)
    async def api_error(_: Request, exc: APIError):
        return JSONResponse({"message": exc.message}, status_code=exc.status_code)

    @app.get("/studio")
    def index():
        return FileResponse(root / "index.html")

    app.include_router(router)
    app.mount("/assets", StaticFiles(directory=root / "assets"))
    app.mount("/studio-assets", StaticFiles(directory=root / "studio-assets"))
    return app


if __name__ == "__main__":
    root = Path(os.environ["STUDIO_WEB_ROOT"]).resolve(strict=True)
    token = os.environ.pop("STUDIO_SESSION")
    app = application(root, token, os.getppid())

    class LocalServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started:
                os.write(1, b"STUDIO_READY\n")

    config = uvicorn.Config(
        app,
        host=HOST,
        port=PORT,
        access_log=False,
        log_config=None,
        proxy_headers=False,
        server_header=False,
        loop="asyncio",
        http="h11",
        ws="none",
        limit_concurrency=16,
        timeout_keep_alive=5,
    )
    LocalServer(config).run()
