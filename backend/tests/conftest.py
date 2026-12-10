"""Fixtures communes : base SQLite en mémoire, schéma appliqué, catégories chargées."""
from pathlib import Path

import pytest

from app.core.config import load_categories
from app.db.connection import connect
from app.db.migrate import migrate
from app.db.seed import sync_categories


@pytest.fixture
def db():
    connection = connect(":memory:")
    migrate(connection)
    sync_categories(connection, load_categories())
    yield connection
    connection.close()


def add_article(db, url_hash, title="Titre", published_at=None, cluster_id=None, description=None):
    """Insère un article minimal et retourne son id."""
    cursor = db.execute(
        "INSERT INTO articles (url_hash, canonical_url, title, description, published_at, cluster_id)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (url_hash, f"https://exemple.org/{url_hash}", title, description, published_at, cluster_id),
    )
    db.commit()
    return cursor.lastrowid


# ------------------------------------------------------------------ API


@pytest.fixture
def feed_routes():
    """Flux simulés servis à l'application : URL -> httpx.Response, exception ou fonction(request)."""
    return {}


@pytest.fixture
def llm():
    """Faux modèle (jamais de vrai Ollama dans les tests) ; modifiable : ``llm.reachable``, ``llm.responder``..."""
    from fake_llm import FakeProvider

    return FakeProvider()


@pytest.fixture
def api(tmp_path, feed_routes, llm):
    """Client de test de l'API, sur une base temporaire, un faux accès réseau et un faux modèle."""
    from fastapi.testclient import TestClient

    from app.core.config import load_settings
    from app.main import create_app
    from feeds import make_client

    settings = load_settings()
    profile_copy = tmp_path / "profile.md"
    profile_copy.write_text((Path(__file__).resolve().parents[2] / "config" / "profile.md").read_text(encoding="utf-8"), encoding="utf-8")
    settings["paths"] = {**settings["paths"], "archive_dir": str(tmp_path / "archive")}
    settings["export"] = {**settings["export"], "icloud_dir": ""}
    settings["ai"] = {**settings["ai"], "profile": str(profile_copy)}
    app = create_app(settings, db_path=tmp_path / "api.db", http_client_factory=lambda: make_client(feed_routes)[0],
                     llm_provider_factory=lambda: llm)
    app.state.config_dir = tmp_path
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.app_instance = app
        yield client
