"""Application FastAPI de DAILY : assemble les routes, la base et la collecte en arrière-plan.

``create_app`` est une fabrique : les tests lui fournissent une base temporaire et un faux client HTTP.
"""
from __future__ import annotations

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

# Seules ces adresses peuvent atteindre l'API : protège d'un site web malveillant qui tenterait de la
# joindre via le navigateur (attaque par « DNS rebinding »). Aucun CORS n'est activé non plus.
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

# Politique de sécurité de l'interface : scripts et styles uniquement depuis l'application elle-même, aucune connexion
# vers un autre site, aucune intégration dans une autre page. Seules les images des articles peuvent venir d'ailleurs.
# (Appliquée à l'interface seulement : la documentation /docs charge ses propres ressources.)
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' https: http: data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


class InterfaceFiles(StaticFiles):
    """Fichiers de l'interface compilée, avec en-têtes de sécurité."""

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
    """Refuse toute mutation provenant d'une origine ou d'un site tiers (protection CSRF)."""
    origin = request.headers.get("origin")
    if origin is not None:
        if origin.strip().lower() == "null" or urlsplit(origin).hostname not in ALLOWED_HOSTS:
            return True
    sec_fetch_site = request.headers.get("sec-fetch-site")
    if sec_fetch_site is not None and sec_fetch_site.strip().lower() not in ("same-origin", "same-site", "none"):
        return True
    referer = request.headers.get("referer")
    if referer is not None and urlsplit(referer).hostname not in ALLOWED_HOSTS:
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
    shared_provider: list[LLMProvider] = []  # créé à la demande, partagé (les clients HTTP sont réutilisables)

    def default_provider() -> LLMProvider:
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
            apply_thresholds(connection, *thresholds_from(settings))  # un seuil modifié s'applique aux évaluations existantes
        finally:
            connection.close()
        fail_interrupted_runs(db_path)
        try:
            yield
        finally:
            if shared_provider and hasattr(shared_provider[0], "close"):
                shared_provider[0].close()

    app = FastAPI(
        title="DAILY",
        version="1.0.0",
        description="API locale de DAILY : FEED (lecteur RSS) et DISCOVER (sélection par IA). Écoute uniquement sur 127.0.0.1.",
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
            return JSONResponse({"detail": "requête inter-sites refusée"}, status_code=403)
        return await call_next(request)
    for module in (articles, folders, sources, runs, ai, discover, daily, settings_api):
        app.include_router(module.router)

    # Monté en dernier : les routes /api et /docs gardent la priorité. Absent tant que l'interface n'est pas compilée.
    interface = resolve_path(settings["paths"].get("frontend_dist", "frontend/dist"))
    if (interface / "index.html").is_file():
        app.mount("/", InterfaceFiles(directory=interface, html=True), name="interface")
    return app
