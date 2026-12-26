"""Tests for configurable iCloud Drive export."""
from __future__ import annotations

from apihelp import add_article, add_source, hours_ago, open_db
from app.core.config import load_settings
from app.export.icloud import configured_icloud_dir, export_all_to_icloud, export_issue_to_icloud
from app.journal.archive import generate_daily_issue


def _seed_daily(db, sid: int, slug: str = "a1") -> int:
    aid = add_article(db, sid, slug, title=f"Article {slug}", published=hours_ago(1))
    db.execute(
        """INSERT INTO ai_evaluations
           (article_id, model, prompt_version, status, category_key, relevance_score, importance_score,
            relevant, daily, reason, is_current)
           VALUES (?, 'gemma4:e4b', 'v0', 'ok', 'quantum_physics', 9, 9, 1, 1, 'Reason.', 1)""",
        (aid,),
    )
    db.commit()
    return aid


def test_export_is_skipped_when_icloud_dir_is_empty(db, tmp_path):
    settings = load_settings()
    settings["export"] = {"icloud_dir": ""}
    assert configured_icloud_dir(settings) is None

    sid = db.execute("INSERT INTO sources (name, feed_url) VALUES ('S', 'https://s.org/f')").lastrowid
    _seed_daily(db, sid)
    issue = generate_daily_issue(db, settings, issue_date="2026-12-08", archive_dir=tmp_path / "archive")

    outcome = export_issue_to_icloud(db, issue["id"], settings, archive_dir=tmp_path / "archive")
    assert outcome.configured is False and outcome.exported is False and outcome.error is None


def test_export_copies_issue_and_index_atomically_and_updates_db(db, tmp_path):
    archive_dir = tmp_path / "archive"
    icloud_dir = tmp_path / "icloud"
    settings = load_settings()
    settings["export"] = {"icloud_dir": str(icloud_dir)}

    sid = db.execute("INSERT INTO sources (name, feed_url) VALUES ('S', 'https://s.org/f')").lastrowid
    _seed_daily(db, sid)
    issue = generate_daily_issue(db, settings, issue_date="2026-12-08", archive_dir=archive_dir)

    outcome = export_issue_to_icloud(db, issue["id"], settings, archive_dir=archive_dir)
    assert outcome.configured is True and outcome.exported is True and outcome.exported_path == "2026-12-08.html"
    assert (icloud_dir / "2026-12-08.html").is_file()
    assert (icloud_dir / "index.html").is_file()
    assert "Latest issue" in (icloud_dir / "index.html").read_text(encoding="utf-8")

    row = db.execute("SELECT exported_path FROM daily_issues WHERE id = ?", (issue["id"],)).fetchone()
    assert row["exported_path"] == "2026-12-08.html"


def test_export_handles_io_error_without_losing_local_archive(db, tmp_path):
    archive_dir = tmp_path / "archive"
    blocked = tmp_path / "not_a_dir"
    blocked.write_text("blocked", encoding="utf-8")
    settings = load_settings()
    settings["export"] = {"icloud_dir": str(blocked)}

    sid = db.execute("INSERT INTO sources (name, feed_url) VALUES ('S', 'https://s.org/f')").lastrowid
    _seed_daily(db, sid)
    issue = generate_daily_issue(db, settings, issue_date="2026-12-08", archive_dir=archive_dir)

    outcome = export_issue_to_icloud(db, issue["id"], settings, archive_dir=archive_dir)
    assert outcome.configured is True and outcome.exported is False and outcome.error is not None
    assert (archive_dir / "2026-12-08.html").is_file()


def test_export_all_and_api_routes(api, tmp_path):
    icloud_dir = tmp_path / "icloud_api"
    db = open_db(api)
    try:
        sid = add_source(db, "Quanta")
        _seed_daily(db, sid)
    finally:
        db.close()

    # Without icloud_dir configured (conftest clears it)
    gen = api.post("/api/daily/generate").json()
    issue_id = gen["issue"]["id"]
    assert gen["issue"]["exported_path"] is None
    manual = api.post(f"/api/daily/issues/{issue_id}/export").json()
    assert manual["configured"] is False and manual["exported"] is False

    # With icloud_dir configured
    api.app_instance.state.settings["export"] = {"icloud_dir": str(icloud_dir)}
    manual2 = api.post(f"/api/daily/issues/{issue_id}/export").json()
    assert manual2["configured"] is True and manual2["exported"] is True
    assert (icloud_dir / manual2["exported_path"]).is_file()
    assert (icloud_dir / "index.html").is_file()
    assert api.get(f"/api/daily/issues/{issue_id}").json()["exported_path"] == manual2["exported_path"]
    assert api.post("/api/daily/issues/999/export").status_code == 404

    db = open_db(api)
    try:
        copied, err = export_all_to_icloud(db, api.app_instance.state.settings, archive_dir=tmp_path / "archive")
        assert copied == 1 and err is None
    finally:
        db.close()
