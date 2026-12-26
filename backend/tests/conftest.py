"""Shared fixtures: in-memory SQLite database, schema migrated, categories loaded."""
from pathlib import Path

import pytest

from app.core.config import load_categories
from app.db.connection import connect
from app.db.migrate import migrate
from app.db.seed import sync_categories


@pytest.fixture(autouse=True)
def _ignore_local_settings(monkeypatch):
    """Prevent the developer's personal config/settings.local.toml from leaking into tests."""
    monkeypatch.setenv("DAILY_IGNORE_LOCAL_SETTINGS", "1")


@pytest.fixture
def db():
    connection = connect(":memory:")
    migrate(connection)
    sync_categories(connection, load_categories())
    yield connection
    connection.close()


def add_article(db, url_hash, title="Title", published_at=None, cluster_id=None, description=None):
    """Insert a minimal article and return its id."""
    cursor = db.execute(
        "INSERT INTO articles (url_hash, canonical_url, title, description, published_at, cluster_id)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (url_hash, f"https://example.org/{url_hash}", title, description, published_at, cluster_id),
    )
    db.commit()
    return cursor.lastrowid


# ------------------------------------------------------------------ API


@pytest.fixture
def feed_routes():
    """Mock feeds served to the app: URL -> httpx.Response, exception, or callable(request)."""
    return {}


@pytest.fixture
def llm():
    """Fake model (never a real Ollama in tests); mutable: ``llm.reachable``, ``llm.responder``..."""
    from fake_llm import FakeProvider

    return FakeProvider()


@pytest.fixture
def api(tmp_path, feed_routes, llm):
    """API test client backed by a temp database, mock HTTP client, and fake model."""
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
