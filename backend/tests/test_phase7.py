"""Phase 7 tests: advanced FTS5 search, FEED status filter, /api/settings, daily job, and launchd."""
from __future__ import annotations

import plistlib
import sys
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import pytest

from apihelp import add_article, add_source, hours_ago, open_db
from app.api.articles import fts_query
from app.core.config import load_settings
from app.pipeline.daily_job import run_daily_job
from fake_llm import FakeProvider
from feeds import make_client, ok, rss


@pytest.fixture
def db(api):
    connection = open_db(api)
    yield connection
    connection.close()


def test_fts_query_supports_phrases_exclusions_and_stays_safe():
    assert fts_query('black hole') == '"black" "hole"*'
    assert fts_query('"black hole" -podcast') == '"black hole" NOT "podcast"'
    assert fts_query('-podcast') is None
    assert fts_query('AND OR NEAR * :') == '"AND" "OR" "NEAR"*'


def test_feed_advanced_search_and_status_filter(api, db):
    sid = add_source(db, "Quanta")
    a1 = add_article(db, sid, "a1", title="Supermassive black hole discovered", published=hours_ago(1))
    a2 = add_article(db, sid, "a2", title="Black hole podcast of the week", published=hours_ago(2))
    db.execute(
        """INSERT INTO ai_evaluations
           (article_id, model, prompt_version, status, category_key, relevance_score, importance_score,
            relevant, daily, reason, is_current)
           VALUES (?, 'm', 'v0', 'ok', 'astrophysics_cosmology', 9, 9, 1, 1, 'R', 1)""",
        (a1,),
    )
    db.commit()

    found = [item["id"] for item in api.get("/api/articles", params={"q": '"black hole" -podcast'}).json()["items"]]
    assert found == [a1]
    assert [item["id"] for item in api.get("/api/articles", params={"status": "daily"}).json()["items"]] == [a1]
    assert [item["id"] for item in api.get("/api/articles", params={"status": "relevant"}).json()["items"]] == [a1]
    assert a2 != a1


def test_settings_get_and_put_updates_profile_local_toml_and_thresholds(api, db, tmp_path):
    sid = add_source(db, "S")
    aid = add_article(db, sid, "1", title="Test", published=hours_ago(1))
    db.execute(
        """INSERT INTO ai_evaluations
           (article_id, model, prompt_version, status, category_key, relevance_score, importance_score,
            relevant, daily, reason, is_current)
           VALUES (?, 'm', 'v0', 'ok', 'economy', 8, 6, 1, 0, 'R', 1)""",
        (aid,),
    )
    db.commit()

    current = api.get("/api/settings").json()
    assert "relevance_min_for_discover" in current
    assert current["ollama_model"]
    assert isinstance(current["available_models"], list)

    updated = api.put(
        "/api/settings",
        json={
            "profile": "New editorial profile.\n",
            "relevance_min_for_discover": 9,
            "importance_min_for_daily": 6,
            "max_world": 12,
            "icloud_dir": str(tmp_path / "icloud"),
        },
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["profile"] == "New editorial profile.\n"
    assert (body["relevance_min_for_discover"], body["importance_min_for_daily"], body["max_world"]) == (9, 6, 12)
    assert (tmp_path / "settings.local.toml").is_file()

    # apply_thresholds recomputed immediately: importance 6 >= 6 => daily = 1 (and relevant = 1 since daily => relevant)
    row = db.execute("SELECT relevant, daily FROM ai_evaluations WHERE article_id = ?", (aid,)).fetchone()
    assert (row["relevant"], row["daily"]) == (1, 1)
    assert api.put("/api/settings", json={"relevance_min_for_discover": 99}).status_code == 422


def test_daily_job_runs_collect_evaluate_daily_and_icloud_and_tolerates_ollama_down(tmp_path):
    db_path = tmp_path / "daily.db"
    archive_dir = tmp_path / "archive"
    icloud_dir = tmp_path / "icloud"
    settings = load_settings()
    settings["paths"] = {**settings["paths"], "database": str(db_path), "archive_dir": str(archive_dir)}
    settings["export"] = {"icloud_dir": str(icloud_dir)}

    from app.db.connection import connect
    from app.db.migrate import migrate

    conn = connect(db_path)
    migrate(conn)
    conn.execute("INSERT INTO sources (name, feed_url) VALUES ('Quanta', 'https://q.org/feed')")
    conn.commit()
    conn.close()

    recent_pub = format_datetime(datetime.now(timezone.utc) - timedelta(hours=1), usegmt=True)
    feed_xml = rss(
        [{"title": "Major agreement in Geneva", "link": "https://q.org/1", "pub": recent_pub}],
        title="Quanta",
    )
    client, _ = make_client({"https://q.org/feed": ok(feed_xml)})

    # 1) Ollama offline -> collection succeeds, evaluation skipped with note
    down_provider = FakeProvider(reachable=False)
    report1 = run_daily_job(settings, db_path=db_path, archive_dir=archive_dir, client=client, provider=down_provider)
    assert report1.collect_status == "succeeded" and report1.articles_new == 1
    assert report1.articles_evaluated == 0 and report1.issue_id is None
    assert report1.note and "evaluation skipped" in report1.note

    # 2) Ollama ready -> evaluates article, generates DAILY, and exports to iCloud
    ok_provider = FakeProvider(reachable=True, installed=True)
    report2 = run_daily_job(settings, db_path=db_path, archive_dir=archive_dir, client=client, provider=ok_provider)
    assert report2.articles_evaluated == 1 and report2.articles_relevant == 1
    assert report2.issue_id is not None and report2.exported_path is not None
    assert (icloud_dir / report2.exported_path).is_file()
    assert (icloud_dir / "index.html").is_file()


def test_install_launchd_builds_valid_plist(tmp_path):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    try:
        from install_launchd import build_plist

        data = plistlib.loads(build_plist(6, 45, project_root=tmp_path))
        assert data["Label"] == "com.daily.job"
        assert data["StartCalendarInterval"] == {"Hour": 6, "Minute": 45}
        assert data["ProgramArguments"] == [str(tmp_path / ".venv" / "bin" / "python"), str(tmp_path / "scripts" / "daily_job.py")]
    finally:
        sys.path.remove(str(scripts_dir))
