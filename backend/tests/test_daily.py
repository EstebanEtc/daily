"""Tests de la sélection DAILY, des instantanés figés, du journal HTML sans JS et des routes API."""
from __future__ import annotations

from datetime import datetime, timezone

from apihelp import add_article, add_source, hours_ago, open_db
from app.core.config import load_settings
from app.journal.archive import generate_daily_issue, load_issue
from app.journal.render import render_issue_html
from app.selection.daily import select_daily_candidates


def _add_eval(
    db, article_id: int, *, category_key: str = "geopolitics_diplomacy", relevance: int = 8,
    importance: int = 8, daily: bool = True, reason: str = "Raison éditoriale.",
) -> None:
    db.execute("UPDATE ai_evaluations SET is_current = 0 WHERE article_id = ?", (article_id,))
    db.execute(
        """INSERT INTO ai_evaluations
           (article_id, model, prompt_version, status, category_key, relevance_score, importance_score,
            relevant, daily, reason, is_current)
           VALUES (?, 'gemma4:e4b', 'v0', 'ok', ?, ?, ?, ?, ?, ?, 1)""",
        (article_id, category_key, relevance, importance, int(daily or relevance >= 7), int(daily), reason),
    )
    db.commit()


def test_select_daily_respects_section_caps_and_allows_empty_sections(db):
    settings = load_settings()
    settings["daily"] = {
        "max_world": 2,
        "max_physics_mathematics": 1,
        "max_scientific_breakthroughs": 3,
        "max_something_different": 1,
    }
    sid = db.execute("INSERT INTO sources (name, feed_url) VALUES ('S', 'https://s.org/f')").lastrowid
    db.commit()

    # 3 articles World (plafond 2), 1 physique, 0 percées scientifiques
    a1 = add_article(db, sid, "w1", title="World 1", published=hours_ago(1))
    a2 = add_article(db, sid, "w2", title="World 2", published=hours_ago(2))
    a3 = add_article(db, sid, "w3", title="World 3", published=hours_ago(3))
    p1 = add_article(db, sid, "p1", title="Physique 1", published=hours_ago(1))
    _add_eval(db, a1, category_key="geopolitics_diplomacy", importance=7)
    _add_eval(db, a2, category_key="economy", importance=10)
    _add_eval(db, a3, category_key="conflicts_defense", importance=8)
    _add_eval(db, p1, category_key="quantum_physics", importance=9)

    selection = select_daily_candidates(db, settings, issue_date="2026-12-05")
    assert [sec.key for sec in selection.sections] == ["world", "physics_mathematics"]  # aucun quota minimum
    assert [item.article_id for item in selection.sections[0].items] == [a2, a3]       # trié par importance
    assert [item.article_id for item in selection.sections[1].items] == [p1]


def test_repeat_window_excludes_same_article_and_same_cluster_across_days(db, tmp_path):
    settings = load_settings()
    settings["dedup"] = {**settings["dedup"], "daily_repeat_window_days": 7}
    sid = db.execute("INSERT INTO sources (name, feed_url) VALUES ('S', 'https://s.org/f')").lastrowid
    cid = db.execute("INSERT INTO story_clusters DEFAULT VALUES").lastrowid
    db.commit()

    older = add_article(db, sid, "c1", title="Sujet commun v1", published=hours_ago(24))
    newer = add_article(db, sid, "c2", title="Sujet commun v2", published=hours_ago(2))
    fresh = add_article(db, sid, "fresh", title="Autre sujet", published=hours_ago(1))
    db.execute("UPDATE articles SET cluster_id = ? WHERE id IN (?, ?)", (cid, older, newer))
    db.commit()

    _add_eval(db, older, importance=9)
    _add_eval(db, newer, importance=9)
    _add_eval(db, fresh, importance=8)

    # Jour 1 : seul older existe encore comme représentant si newer n'était pas là -> simulons en publiant older le 2026-12-04
    db.execute("INSERT INTO daily_issues (issue_date, revision) VALUES ('2026-12-04', 1)")
    db.execute("INSERT INTO daily_issue_items (issue_id, article_id, section, rank, reason_snapshot) VALUES (1, ?, 'world', 1, 'R')", (older,))
    db.commit()

    selection = select_daily_candidates(db, settings, issue_date="2026-12-05")
    picked_ids = [item.article_id for sec in selection.sections for item in sec.items]
    assert picked_ids == [fresh]  # newer du même cluster est exclu, fresh passe


def test_issue_snapshot_is_frozen_and_second_generation_creates_revision(db, tmp_path):
    settings = load_settings()
    archive_dir = tmp_path / "archive"
    sid = db.execute("INSERT INTO sources (name, feed_url) VALUES ('Quanta', 'https://q.org/f')").lastrowid
    db.commit()
    aid = add_article(db, sid, "a1", title="Percée majeure", published=hours_ago(1))
    _add_eval(db, aid, category_key="quantum_physics", importance=9, reason="Raison figée v1.")

    issue1 = generate_daily_issue(db, settings, issue_date="2026-12-05", archive_dir=archive_dir)
    assert issue1 is not None and issue1["revision"] == 1
    assert (archive_dir / "2026-12-05.html").is_file()
    assert (archive_dir / "index.html").is_file()

    # Réévaluation ultérieure : l'ancien numéro figé ne change PAS
    _add_eval(db, aid, category_key="other", importance=1, daily=False, reason="Nouvelle raison.")
    reloaded = load_issue(db, issue1["id"])
    assert reloaded["sections"][0]["items"][0]["reason_snapshot"] == "Raison figée v1."

    # Forçage manuel et nouvelle génération le même jour -> révision 2
    db.execute("INSERT INTO article_overrides (article_id, relevant, daily, category_key) VALUES (?, 1, 1, 'quantum_physics')", (aid,))
    db.commit()
    issue2 = generate_daily_issue(db, settings, issue_date="2026-12-05", archive_dir=archive_dir)
    assert issue2 is not None and issue2["revision"] == 2
    assert (archive_dir / "2026-12-05-r2.html").is_file()
    assert "2026-12-05-r2.html" in (archive_dir / "index.html").read_text(encoding="utf-8")


def test_html_is_standalone_without_js_and_escapes_untrusted_content():
    html_out = render_issue_html({
        "issue_date": "2026-12-05",
        "revision": 1,
        "sections": [{
            "key": "world",
            "label": "World",
            "items": [{
                "title": "Titre <script>alert(1)</script>",
                "description": "Texte <img onerror=alert(1)>",
                "url": "javascript:alert(1)",
                "published_at": "2026-12-05T08:00:00Z",
                "first_seen_at": "2026-12-05T08:00:00Z",
                "sources": [{"id": 1, "name": "Source <x>"}],
                "category_label": "Géopolitique",
                "reason_snapshot": "Raison <b>importante</b>.",
            }],
        }],
    })
    assert "<script" not in html_out.lower()
    assert "javascript:alert" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert 'href="index.html"' in html_out
    assert 'href="#world"' in html_out


def test_daily_api_flow_empty_then_generated_and_shared_read_state(api):
    db = open_db(api)
    try:
        sid = add_source(db, "Quanta")
        empty = api.post("/api/daily/generate").json()
        assert empty == {"created": False, "issue": None, "message": "Aucun article retenu pour DAILY aujourd'hui."}
        assert api.get("/api/daily/issues").json() == []

        aid = add_article(db, sid, "m1", title="Découverte majeure", published=hours_ago(1))
        _add_eval(db, aid, category_key="quantum_physics", importance=9, reason="Découverte clé.")
    finally:
        db.close()

    res = api.post("/api/daily/generate")
    assert res.status_code == 200
    payload = res.json()
    assert payload["created"] is True
    issue_id = payload["issue"]["id"]
    assert payload["issue"]["has_html"] is True
    assert payload["issue"]["sections"][0]["key"] == "physics_mathematics"

    # L'état lu est partagé entre FEED, DISCOVER et DAILY
    api.patch(f"/api/articles/{aid}/state", json={"is_read": True, "is_favorite": True})
    detail = api.get(f"/api/daily/issues/{issue_id}").json()
    assert detail["sections"][0]["items"][0]["is_read"] is True
    assert detail["sections"][0]["items"][0]["is_favorite"] is True

    html_resp = api.get(f"/api/daily/issues/{issue_id}/html")
    assert html_resp.status_code == 200
    assert "default-src 'none'" in html_resp.headers["Content-Security-Policy"]
    assert "Découverte majeure" in html_resp.text
    assert api.get("/api/daily/issues/999").status_code == 404
    assert api.get("/api/daily/issues/999/html").status_code == 404
