from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.main import CONTENT_SECURITY_POLICY, create_app


@pytest.fixture
def dist(tmp_path) -> Path:
    interface = tmp_path / "dist"
    (interface / "assets").mkdir(parents=True)
    (interface / "index.html").write_text("<!doctype html><title>DAILY-TEST</title><div id=root></div>")
    (interface / "assets" / "app.js").write_text("console.log('ok')")
    (tmp_path / "secret.txt").write_text("hors de l'interface")
    return interface


def client_for(tmp_path, dist: Path | None) -> TestClient:
    settings = load_settings()
    settings["paths"] = {**settings["paths"], "frontend_dist": str(dist or tmp_path / "absent")}
    return TestClient(create_app(settings, db_path=tmp_path / "static.db"), base_url="http://127.0.0.1")


def test_interface_is_served_at_the_root_with_security_headers(tmp_path, dist):
    with client_for(tmp_path, dist) as client:
        page = client.get("/")
        assert page.status_code == 200 and "DAILY-TEST" in page.text
        assert page.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
        assert page.headers["x-content-type-options"] == "nosniff"
        assert page.headers["referrer-policy"] == "no-referrer"
        asset = client.get("/assets/app.js")
        assert asset.status_code == 200 and "content-security-policy" in asset.headers


def test_csp_forbids_remote_scripts_framing_and_foreign_connections():
    for directive in ("default-src 'self'", "script-src 'self'", "connect-src 'self'", "frame-ancestors 'none'", "object-src 'none'"):
        assert directive in CONTENT_SECURITY_POLICY
    assert "'unsafe-inline'" not in CONTENT_SECURITY_POLICY and "'unsafe-eval'" not in CONTENT_SECURITY_POLICY


def test_api_and_docs_keep_priority_over_the_interface(tmp_path, dist):
    with client_for(tmp_path, dist) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        docs = client.get("/docs")
        assert docs.status_code == 200 and "swagger" in docs.text.lower()
        assert "content-security-policy" not in docs.headers           # la documentation charge ses propres ressources
        assert client.get("/openapi.json").status_code == 200
        assert "content-security-policy" not in client.get("/api/health").headers


@pytest.mark.parametrize("path", ["/inexistant", "/assets/absent.js", "/..%2fsecret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt"])
def test_unknown_paths_and_traversal_attempts_are_404(tmp_path, dist, path):
    with client_for(tmp_path, dist) as client:
        response = client.get(path)
        assert response.status_code == 404 and "hors de l'interface" not in response.text


def test_without_a_built_interface_only_the_api_is_served(tmp_path):
    with client_for(tmp_path, None) as client:
        assert client.get("/").status_code == 404
        assert client.get("/api/health").status_code == 200


def test_other_host_names_are_refused_for_the_interface_too(tmp_path, dist):
    with client_for(tmp_path, dist) as client:
        assert client.get("/", headers={"host": "evil.example.com"}).status_code == 400
