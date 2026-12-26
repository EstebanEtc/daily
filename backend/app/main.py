"""FastAPI application for DAILY: wires together routes, database, and background collection.

``create_app`` is a factory: tests pass a temporary database and a fake HTTP client.
"""
from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from app.api import ai, articles, daily, discover, folders, runs, settings as settings_api, sources
from app.ai.provider import LLMProvider, OllamaProvider
from app.collector.fetch import make_client
from app.core.config import load_categories, load_settings, resolve_path
from app.db.connection import connect
from app.db.migrate import migrate
from app.db.seed import sync_categories
from app.selection.thresholds import apply_thresholds, thresholds_from
from app.pipeline.manager import PipelineManager, fail_interrupted_runs

# Only these hosts can reach the API: protects against a malicious website attempting to
# contact it via the browser (DNS rebinding attack). No CORS is enabled either.
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

# Security policy for the UI: scripts and styles only from the app itself, no connections
# to external sites, no embedding in another page. Only article images may load externally.
# (Applied to the UI only: the /docs documentation loads its own assets.)
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' https: http: data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


class InterfaceFiles(StaticFiles):
    """Compiled frontend files served with security headers."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if path in ("", "index.html") or response.media_type == "text/html":
            response.headers["Cache-Control"] = "no-cache"
        return response


_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _is_cross_site_request(request: Request) -> bool:
    """Reject any mutating request originating from a third-party origin or site (CSRF protection)."""
    sec_fetch_site = request.headers.get("sec-fetch-site")
    if sec_fetch_site is not None and sec_fetch_site.strip().lower() not in ("same-origin", "none"):
        return True

    host_header = request.headers.get("host")
    has_host = host_header is not None
    host_port: int | None = None
    if has_host:
        try:
            host_port = urlsplit(f"//{host_header.strip()}").port
        except ValueError:
            return True

    def _is_allowed_source(raw: str) -> bool:
        try:
            parsed = urlsplit(raw)
            port = parsed.port
        except ValueError:
            return False
        if parsed.hostname not in ALLOWED_HOSTS:
            return False
        if has_host and port != host_port:
            return False
        return True

    origin = request.headers.get("origin")
    if origin is not None:
        if origin.strip().lower() == "null" or not _is_allowed_source(origin):
            return True
    referer = request.headers.get("referer")
    if referer is not None and not _is_allowed_source(referer):
        return True
    return False


def create_app(
    settings: dict | None = None,
    db_path: Path | str | None = None,
    http_client_factory: Callable[[], httpx.Client] | None = None,
    llm_provider_factory: Callable[[], LLMProvider] | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    db_path = Path(db_path) if db_path else resolve_path(settings["paths"]["database"])
    client_factory = http_client_factory or (lambda: make_client(settings["collector"]))
    shared_provider: list[LLMProvider] = []  # lazily created and shared (HTTP clients are reusable)
    provider_lock = threading.Lock()

    def default_provider() -> LLMProvider:
        with provider_lock:
            if not shared_provider:
                shared_provider.append(OllamaProvider(settings["ollama"]))
            return shared_provider[0]

    provider_factory = llm_provider_factory or default_provider

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        connection = connect(db_path)
        try:
            migrate(connection)
            sync_categories(connection, load_categories())
            apply_thresholds(connection, *thresholds_from(settings))  # updated thresholds apply to existing evaluations
        finally:
            connection.close()
        fail_interrupted_runs(db_path)
        try:
            yield
        finally:
            app.state.collector.shutdown(timeout=2.0)
            with provider_lock:
                if shared_provider and hasattr(shared_provider[0], "close"):
                    shared_provider[0].close()

    app = FastAPI(
        title="DAILY",
        version="1.0.0",
        description="Local DAILY API: FEED (RSS reader), DISCOVER (AI curation), DAILY (morning briefing), and Settings. Listens on 127.0.0.1 only.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db_path = db_path
    app.state.http_client_factory = client_factory
    app.state.llm_provider_factory = provider_factory
    app.state.collector = PipelineManager(db_path, settings, client_factory, provider_factory)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

    @app.middleware("http")
    async def reject_cross_site_mutations(request: Request, call_next):
        if request.method in _MUTATING_METHODS and _is_cross_site_request(request):
            return JSONResponse({"detail": "cross-site request rejected"}, status_code=403)
        return await call_next(request)
    for module in (articles, folders, sources, runs, ai, discover, daily, settings_api):
        app.include_router(module.router)

    # Mounted last so /api and /docs keep priority. Absent until the frontend is built.
    interface = resolve_path(settings["paths"].get("frontend_dist", "frontend/dist"))
    if (interface / "index.html").is_file():
        app.mount("/", InterfaceFiles(directory=interface, html=True), name="interface")
    return app
