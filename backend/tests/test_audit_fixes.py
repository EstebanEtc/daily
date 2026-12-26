"""Validation tests for security and reliability fixes from the audit."""
from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from apihelp import add_article, add_source, hours_ago, open_db
from app.collector.fetch import MAX_FEED_BYTES, fetch_feed, is_public_url
from app.collector.normalize import title_key
from app.core.config import load_settings
from app.main import create_app
from app.pipeline.dedup import assign_title_cluster
from app.pipeline.lock import PipelineFileLock
from feeds import make_client, ok


@pytest.fixture
def db(api):
    connection = open_db(api)
    yield connection
    connection.close()


def test_csrf_blocks_bodyless_mutations_from_foreign_origin_or_referer(api):
    assert api.post("/api/daily/generate", headers={"origin": "https://evil.example"}).status_code == 403
    assert api.post("/api/daily/generate", headers={"origin": "null"}).status_code == 403
    assert api.post("/api/daily/generate", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert api.post("/api/runs/collect", headers={"referer": "https://evil.example/page"}).status_code == 403
    # Legitimate request from the local UI: allowed
    assert api.post("/api/daily/generate", headers={"origin": "http://127.0.0.1", "sec-fetch-site": "same-origin"}).status_code == 200


def test_static_html_sets_cache_control_no_cache(tmp_path):
    interface = tmp_path / "dist"
    interface.mkdir()
    (interface / "index.html").write_text("<!doctype html><title>DAILY</title>")
    settings = load_settings()
    settings["paths"] = {**settings["paths"], "frontend_dist": str(interface)}
    with TestClient(create_app(settings, db_path=tmp_path / "s.db"), base_url="http://127.0.0.1") as client:
        response = client.get("/")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1:8000/feed",
        "http://localhost/feed",
        "http://sub.localhost/feed",
        "http://printer.local/feed",
        "http://api.internal/feed",
        "http://192.168.1.1/feed",
        "http://10.0.0.1/feed",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/feed",
    ],
)
def test_ssrf_guard_rejects_local_and_private_urls(api, bad_url):
    assert is_public_url(bad_url) is False
    client, _ = make_client({})
    res = fetch_feed(client, bad_url, sleep=lambda _: None)
    assert res.status == "error" and "rejected" in (res.error or "")
    assert api.post("/api/sources/preview", json={"url": bad_url}).status_code == 422
    assert api.post("/api/sources", json={"feed_url": bad_url, "name": "Bad"}).status_code == 422


def test_fetch_feed_streams_and_aborts_above_max_feed_bytes():
    oversized = b"x" * (MAX_FEED_BYTES + 1024)
    client, _ = make_client({"https://example.org/big.xml": ok(oversized)})
    res = fetch_feed(client, "https://example.org/big.xml", sleep=lambda _: None)
    assert res.status == "error" and res.error == "feed too large"


def test_title_similarity_clusters_near_duplicates_without_false_positives(db):
    sid = add_source(db, "Press")
    t1 = "A historic climate agreement signed in Geneva today"
    t2 = "Historic climate agreement signed in Geneva today"
    t3 = "Major breakthrough in quantum physics announced at CERN"
    a1 = add_article(db, sid, "a1", title=t1, published=hours_ago(3))
    a2 = add_article(db, sid, "a2", title=t2, published=hours_ago(1))
    a3 = add_article(db, sid, "a3", title=t3, published=hours_ago(1))
    for aid, title in ((a1, t1), (a2, t2), (a3, t3)):
        db.execute("UPDATE articles SET title_key = ? WHERE id = ?", (title_key(title), aid))
    db.commit()

    assert assign_title_cluster(db, a2, min_words=4, window_hours=72, similarity_threshold=0.85) is True
    assert assign_title_cluster(db, a3, min_words=4, window_hours=72, similarity_threshold=0.85) is False

    r1 = db.execute("SELECT cluster_id, dedup_method, dedup_score FROM articles WHERE id = ?", (a1,)).fetchone()
    r2 = db.execute("SELECT cluster_id, dedup_method, dedup_score FROM articles WHERE id = ?", (a2,)).fetchone()
    r3 = db.execute("SELECT cluster_id FROM articles WHERE id = ?", (a3,)).fetchone()
    assert r1["cluster_id"] is not None and r1["cluster_id"] == r2["cluster_id"]
    assert r2["dedup_method"] == "title_similar" and 0.85 <= r2["dedup_score"] < 1.0
    assert r3["cluster_id"] is None


def test_pipeline_file_lock_is_mutually_exclusive(tmp_path):
    db_path = tmp_path / "daily.db"
    first = PipelineFileLock(db_path)
    second = PipelineFileLock(db_path)
    assert first.acquire() is True
    assert second.acquire() is False
    first.release()
    assert second.acquire() is True
    second.release()


def test_run_py_is_already_running_helper(monkeypatch):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    try:
        import run as run_script

        monkeypatch.setattr(
            run_script.httpx,
            "get",
            lambda url, timeout, trust_env=True: httpx.Response(200, json={"status": "ok"}) if trust_env is False else httpx.Response(500),
        )
        assert run_script.is_already_running("127.0.0.1", 8000) is True

        def fail(_url, timeout, trust_env=True):
            raise httpx.ConnectError("refused")

        monkeypatch.setattr(run_script.httpx, "get", fail)
        assert run_script.is_already_running("127.0.0.1", 8000) is False
    finally:
        sys.path.remove(str(scripts_dir))
