"""Round-2 audit regression tests (SSRF, CSRF, FTS5, TOML, prompts, locks, validation, read-only status)."""
from __future__ import annotations

import socket
import tomllib
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import HTTPException

from apihelp import add_article, add_source, hours_ago, open_db
from app.ai.errors import LLMError
from app.ai.evaluator import evaluate_article
from app.ai.ollama import ChatResult
from app.ai.prompts import MAX_SOURCE_CHARS, MAX_TITLE_CHARS, build_messages
from app.api.articles import fts_query
from app.api.sources import _validate_http_url
from app.collector.discover import discover_feed_urls
from app.collector.fetch import fetch_feed, is_public_url
from app.core.config import save_local_settings
from app.export.icloud import export_all_to_icloud, export_issue_to_icloud
from app.pipeline.lock import PipelineFileLock
from app.pipeline.manager import fail_interrupted_runs
from app.selection.prefilter import freshness_since
from feeds import make_client, ok, rss


@pytest.fixture
def db(api):
    connection = open_db(api)
    yield connection
    connection.close()


# ================================================================== SSRF & malformed URLs


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://0x7f000001/feed",
        "http://127.1/feed",
        "http://2130706433/feed",
        "http://0177.0.0.1/feed",
        "http://[64:ff9b::127.0.0.1]/feed",
    ],
)
def test_ssrf_blocks_alternate_ipv4_and_nat64_literals(bad_url):
    assert is_public_url(bad_url) is False
    client, received = make_client({})
    try:
        res = fetch_feed(client, bad_url, sleep=lambda _: None)
        assert res.status == "error" and "rejected" in (res.error or "")
        assert received == []
    finally:
        client.close()


@pytest.mark.parametrize("resolved_ip", ["127.0.0.1", "::1"])
def test_ssrf_blocks_dns_resolving_to_loopback(monkeypatch, resolved_ip):
    family = socket.AF_INET6 if ":" in resolved_ip else socket.AF_INET
    addr = (resolved_ip, 0, 0, 0) if ":" in resolved_ip else (resolved_ip, 0)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(family, socket.SOCK_STREAM, 6, "", addr)],
    )
    assert is_public_url("https://rebind.example.org/feed", resolve_dns=True) is False
    client, received = make_client({})
    try:
        res = fetch_feed(client, "https://rebind.example.org/feed", resolve_dns=True, sleep=lambda _: None)
        assert res.status == "error" and "rejected" in (res.error or "")
        assert received == []
    finally:
        client.close()


def test_ssrf_blocks_one_hop_redirect_without_requesting_private_target():
    secret_url = "http://127.0.0.1:8000/secret"
    client, received = make_client(
        {
            "https://public.example.org/feed": httpx.Response(302, headers={"Location": secret_url}),
            secret_url: ok(b"SECRET"),
        }
    )
    try:
        res = fetch_feed(client, "https://public.example.org/feed", sleep=lambda _: None)
        assert res.status == "error" and "redirect" in (res.error or "")
        assert [str(req.url) for req in received] == ["https://public.example.org/feed"]
    finally:
        client.close()


def test_ssrf_blocks_two_hop_redirect_through_loopback():
    hop1 = "http://127.0.0.1/hop"
    hop2 = "https://other.example.org/final.xml"
    client, received = make_client(
        {
            "https://public.example.org/start": httpx.Response(302, headers={"Location": hop1}),
            hop1: httpx.Response(302, headers={"Location": hop2}),
            hop2: ok(rss([{"title": "Final", "link": "https://other.example.org/1"}])),
        }
    )
    try:
        res = fetch_feed(client, "https://public.example.org/start", sleep=lambda _: None)
        assert res.status == "error" and "redirect" in (res.error or "")
        assert [str(req.url) for req in received] == ["https://public.example.org/start"]
    finally:
        client.close()


def test_fetch_feed_never_raises_on_invalid_url():
    client, _ = make_client({"https://example.org/bad": httpx.InvalidURL("malformed")})
    try:
        res = fetch_feed(client, "https://example.org/bad", sleep=lambda _: None)
        assert res.status == "error" and "InvalidURL" in (res.error or "")
    finally:
        client.close()


def test_discover_feed_urls_survives_malformed_href():
    html = (
        b'<html><head>'
        b'<link rel="alternate" type="application/rss+xml" href="http://[::1">'
        b'<link rel="alternate" type="application/rss+xml" href="/valid.xml">'
        b'</head></html>'
    )
    assert discover_feed_urls(html, "https://example.org/news") == ["https://example.org/valid.xml"]


def test_validate_http_url_and_preview_reject_malformed_ipv6(api):
    with pytest.raises(HTTPException) as exc:
        _validate_http_url("http://[::1")
    assert exc.value.status_code == 422
    assert api.post("/api/sources/preview", json={"url": "http://[::1"}).status_code == 422


# ================================================================== CSRF


def test_csrf_rejects_malformed_origin_cross_port_and_same_site(api):
    assert api.post("/api/daily/generate", headers={"origin": "http://[::1"}).status_code == 403
    assert (
        api.post(
            "/api/daily/generate",
            headers={"host": "127.0.0.1:8000", "origin": "http://127.0.0.1:9999"},
        ).status_code
        == 403
    )
    assert api.post("/api/daily/generate", headers={"sec-fetch-site": "same-site"}).status_code == 403


# ================================================================== FTS5 query parsing


def test_fts_query_keeps_hyphenated_terms_and_applies_exclusions():
    for term in ("covid-19", "x-ray", "state-of-the-art"):
        q = fts_query(term)
        assert q is not None and "NOT" not in q

    assert fts_query("covid-19") == '"covid" "19"*'
    assert fts_query("x-ray") == '"x" "ray"*'
    assert fts_query("state-of-the-art") == '"state" "of" "the" "art"*'
    assert fts_query("quantum -podcast") == '"quantum"* NOT "podcast"'
    assert fts_query('quantum -"black hole"') == '"quantum"* NOT "black hole"'
    assert fts_query('"black hole" -podcast') == '"black hole" NOT "podcast"'
    assert fts_query("-podcast") is None


# ================================================================== TOML serialization


def test_save_local_settings_round_trips_control_chars_and_nested_dicts(tmp_path):
    payload = {
        "export": {"icloud_dir": "dir\twith\rcontrols\x07end"},
        "nested": {
            "label": "line1\r\nline2\t\"quoted\"\\slash\x07",
            "deep": {"enabled": True, "count": 42, "tags": ["a\tb", "c\x07d"]},
        },
    }
    save_local_settings(payload, tmp_path)
    raw = (tmp_path / "settings.local.toml").read_text(encoding="utf-8")
    parsed = tomllib.loads(raw)
    assert parsed == payload


# ================================================================== Prompts


def test_build_messages_does_not_expand_profile_placeholders_and_truncates_fields():
    template = "Scale:\n{{scale_description}}\nProfile:\n{{profile}}\nCategories:\n{{categories}}"
    profile = "Keep {{note}} literally and do not expand {{categories}} here."
    categories = [{"key": "physics", "label": "Physics", "daily_section": "physics_mathematics"}]
    long_title = "T" * (MAX_TITLE_CHARS + 100)
    long_source = "S" * (MAX_SOURCE_CHARS + 50)

    messages = build_messages(
        template,
        profile,
        categories,
        {"title": long_title, "source_name": long_source, "published_at": "2026-06-01T00:00:00Z", "description": "Body"},
    )
    system_msg, user_msg = messages[0]["content"], messages[1]["content"]
    assert "{{note}}" in system_msg
    assert "do not expand {{categories}} here." in system_msg
    assert system_msg.count("- physics: Physics") == 1

    lines = dict(line.split(": ", 1) for line in user_msg.splitlines() if line.startswith(("Title: ", "Source: ")))
    assert lines["Title"] == "T" * MAX_TITLE_CHARS + "…"
    assert lines["Source"] == "S" * MAX_SOURCE_CHARS + "…"


# ================================================================== Pipeline lock


def test_fail_interrupted_runs_skips_when_file_lock_is_held(db, api):
    run_id = db.execute("INSERT INTO pipeline_runs (status) VALUES ('running')").lastrowid
    db.commit()

    lock = PipelineFileLock(api.app_instance.state.db_path)
    assert lock.acquire() is True
    try:
        assert fail_interrupted_runs(api.app_instance.state.db_path) == 0
        row = db.execute("SELECT status FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
        assert row["status"] == "running"
    finally:
        lock.release()

    assert fail_interrupted_runs(api.app_instance.state.db_path) == 1
    row = db.execute("SELECT status FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
    assert row["status"] == "failed"


# ================================================================== Evaluator mixed failures


def test_evaluate_article_reports_technical_failure_when_last_attempt_is_llm_error():
    calls = 0

    def chat(_messages):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ChatResult(content="not valid json")
        raise LLMError("connection reset")

    record = evaluate_article(chat, [{"role": "user", "content": "hi"}], {"other"}, scale_max=10, max_attempts=2)
    assert record.ok is False
    assert record.raw == "not valid json"
    assert record.technical_failure is True


# ================================================================== Prefilter timezone handling


def test_freshness_since_converts_non_utc_datetime_to_utc():
    now_plus_2 = datetime(2026, 6, 10, 14, 0, 0, tzinfo=timezone(timedelta(hours=2)))
    assert freshness_since({"prefilter": {"freshness_days": 7}}, now=now_plus_2) == "2026-06-03T12:00:00Z"


# ================================================================== Sources API


def test_create_source_rejects_javascript_site_url(api):
    resp = api.post(
        "/api/sources",
        json={"name": "Bad", "feed_url": "https://example.org/feed.xml", "site_url": "javascript:alert(1)"},
    )
    assert resp.status_code == 422


def test_preview_reports_archived_existing_source(api, db, feed_routes):
    feed_url = "https://example.org/archived.xml"
    sid = add_source(db, "Old", feed_url, archived_at=hours_ago(2))
    feed_routes[feed_url] = ok(rss([{"title": "Story", "link": "https://example.org/1"}]))
    resp = api.post("/api/sources/preview", json={"url": feed_url})
    assert resp.status_code == 200
    body = resp.json()
    assert body["existing_source_id"] == sid
    assert body["existing_source_archived"] is True


# ================================================================== iCloud export traversal guard


def test_export_icloud_rejects_path_traversal(db, tmp_path):
    icloud_dir = tmp_path / "icloud"
    archive_dir = tmp_path / "archive"
    icloud_dir.mkdir()
    archive_dir.mkdir()
    (tmp_path / "evil.html").write_text("<html>evil</html>", encoding="utf-8")

    issue_id = db.execute(
        "INSERT INTO daily_issues (issue_date, html_path) VALUES ('2026-06-10', '../evil.html')"
    ).lastrowid
    db.commit()

    settings = {"export": {"icloud_dir": str(icloud_dir)}, "paths": {"archive_dir": str(archive_dir)}}
    outcome = export_issue_to_icloud(db, issue_id, settings, archive_dir=archive_dir)
    assert outcome.configured is True and outcome.exported is False
    assert outcome.error and "invalid" in outcome.error
    assert not (icloud_dir / "evil.html").exists()

    copied, err = export_all_to_icloud(db, settings, archive_dir=archive_dir)
    assert (copied, err) == (0, None)
    assert not (icloud_dir / "evil.html").exists()


# ================================================================== Read-only AI status


def test_ai_status_performs_no_db_writes(api, db):
    sid = add_source(db, "Quanta")
    a_pass = add_article(db, sid, "p1", title="Quantum result", published=hours_ago(1))
    a_quiz = add_article(db, sid, "q1", title="Quiz of the week", published=hours_ago(1))
    assert db.execute("SELECT COUNT(*) FROM editorial_profiles").fetchone()[0] == 0

    resp = api.get("/api/ai/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["pending"] == 1 and body["rejected"] == 1 and body["profile_version"] == 1

    assert db.execute("SELECT COUNT(*) FROM editorial_profiles").fetchone()[0] == 0
    statuses = dict(
        db.execute("SELECT id, prefilter_status FROM articles WHERE id IN (?, ?)", (a_pass, a_quiz)).fetchall()
    )
    assert statuses == {a_pass: "pending", a_quiz: "pending"}


# ================================================================== Settings validation


def test_put_settings_rejects_whitespace_profile_and_control_chars_in_icloud_dir(api):
    assert api.put("/api/settings", json={"profile": "   \n\t  "}).status_code == 422
    assert api.put("/api/settings", json={"icloud_dir": "/tmp/daily\rbad"}).status_code == 422
