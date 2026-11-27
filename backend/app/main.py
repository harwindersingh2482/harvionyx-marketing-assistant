"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError

from app import config
from app.api import auth, content, insights, research
from app.config import DEFAULT_SECRET, LOCAL_HOSTS, Settings, get_settings
from app.db import init_db
from app.jobs import scheduler
from app.logsetup import configure_basic
from app.version import APP_NAME, __version__

log = logging.getLogger(__name__)


def _check_settings() -> None:
    s = get_settings()
    if s.app_env == "production" and (s.secret_key == DEFAULT_SECRET or len(s.secret_key) < 32):
        raise RuntimeError("Set SECRET_KEY to a random value of 32+ characters before running in production")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _check_settings()
    init_db()
    scheduler.start_scheduler()
    try:
        yield
    finally:
        scheduler.stop_scheduler()


# --------------------------------------------------------------------------- Host header check


def host_name(header: str) -> str:
    """``"127.0.0.1:8765"`` -> ``"127.0.0.1"``, ``"[::1]:8765"`` -> ``"::1"``, lower-case, no trailing dot."""
    h = (header or "").strip().lower()
    if h.startswith("["):
        h = h[1:].split("]", 1)[0]
    elif h.count(":") == 1:
        h = h.split(":", 1)[0]
    return h.rstrip(".")


def host_matches(host: str, allowed: list[str]) -> bool:
    for pattern in allowed:
        if pattern.startswith("*."):
            if host.endswith(pattern[1:]) and len(host) > len(pattern) - 1:
                return True
        elif host == pattern:
            return True
    return False


def allowed_hosts(s: Settings) -> list[str] | None:
    """Hosts the app answers to, or None for "no check".

    The desktop app answers only to this PC's own addresses. That stops "DNS rebinding", where a web
    page you visit points its own name at 127.0.0.1 to talk to the app as if it were you. A server
    deployment lists its public name in ALLOWED_HOSTS (the PUBLIC_API_URL host is added automatically,
    so the website tracking snippet keeps working).
    """
    configured = s.allowed_host_list
    if "*" in configured:
        return None
    desktop = config.FROZEN or bool(s.web_dir and Path(s.web_dir, "index.html").is_file())
    if not configured and not desktop:
        return None
    hosts = [*LOCAL_HOSTS, *configured]
    public = urlparse(s.public_api_url).hostname if s.public_api_url else None
    if public:
        hosts.append(public.lower())
    return hosts


class HostCheckMiddleware:
    """Rejects requests whose Host header is not one of ours (plain ASGI, so it also covers static files)."""

    def __init__(self, app, allowed: list[str]) -> None:
        self.app, self.allowed = app, allowed

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            raw = dict(scope.get("headers") or []).get(b"host", b"").decode("latin-1")
            if not host_matches(host_name(raw), self.allowed):
                log.warning("Refused a request for unknown host %r", raw[:100])
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                body = (b"This address is not allowed. Open Harvionyx from its shortcut or tray icon "
                        b"(http://127.0.0.1). Server owners: add this host name to ALLOWED_HOSTS.")
                await send({"type": "http.response.start", "status": 400,
                            "headers": [(b"content-type", b"text/plain; charset=utf-8"),
                                        (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


# --------------------------------------------------------------------------- factory


def create_app() -> FastAPI:
    s = get_settings()
    configure_basic(s.log_level)
    app = FastAPI(title=APP_NAME, version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware, allow_origins=s.origins, allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    hosts = allowed_hosts(s)
    if hosts is not None:  # added last, so it runs first
        app.add_middleware(HostCheckMiddleware, allowed=hosts)
    @app.exception_handler(OperationalError)
    async def _db_busy(_request: Request, exc: OperationalError) -> JSONResponse:
        # A background job is writing; SQLite already waited busy_timeout. Say so plainly
        # instead of a bare 500.
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            return JSONResponse(status_code=503, headers={"Retry-After": "5"}, content={
                "detail": "The app is busy with a background task. Please try again in a moment."})
        log.exception("Database error")
        return JSONResponse(status_code=500, content={"detail": "Something went wrong inside the app."})

    for r in (auth.router, research.router, content.router, insights.router):
        app.include_router(r, prefix="/api")
    app.include_router(insights.public)
    app.include_router(insights.public, prefix="/api", include_in_schema=False)
    # Desktop/single-process mode: serve the built frontend on the same origin. Mounted last so
    # every API route above wins over a file of the same name.
    if s.web_dir and Path(s.web_dir, "index.html").is_file():
        app.mount("/", StaticFiles(directory=s.web_dir, html=True), name="web")
    return app


app = create_app()
