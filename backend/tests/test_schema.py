"""Tests des règles métier portées par le schéma."""
import sqlite3

import pytest

from conftest import add_article


def add_eval(db, article_id, **overrides):
    values = dict(
        model="m", prompt_version="v1", status="ok", category_key="quantum_physics",
        relevance_score=8, importance_score=5, relevant=1, daily=0, reason="r", is_current=1,
    )
    values.update(overrides)
    columns = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    db.execute(
        f"INSERT INTO ai_evaluations (article_id, {columns}) VALUES (?, {placeholders})",
        (article_id, *values.values()),
    )
    db.commit()


def test_article_url_is_unique(db):
    add_article(db, "h1")
    with pytest.raises(sqlite3.IntegrityError):
        add_article(db, "h1")


def test_one_article_many_sources(db):
    article_id = add_article(db, "h1")
    for index, name in enumerate(("Nature A", "Nature B")):
        db.execute("INSERT INTO sources (name, feed_url) VALUES (?, ?)", (name, f"https://f/{index}"))
        db.execute("INSERT INTO article_sources (article_id, source_id) VALUES (?, ?)", (article_id, index + 1))
    assert db.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM article_sources").fetchone()[0] == 2


def test_only_one_current_evaluation_per_article(db):
    article_id = add_article(db, "h1")
    add_eval(db, article_id)
    with pytest.raises(sqlite3.IntegrityError):
        add_eval(db, article_id)
    db.execute("UPDATE ai_evaluations SET is_current = 0")
    add_eval(db, article_id, relevance_score=9)  # une réévaluation est possible, l'historique reste
    assert db.execute("SELECT COUNT(*) FROM ai_evaluations").fetchone()[0] == 2


def test_scores_are_bounded(db):
    article_id = add_article(db, "h1")
    with pytest.raises(sqlite3.IntegrityError):
        add_eval(db, article_id, relevance_score=11)


def test_representative_is_the_latest_published(db):
    db.execute("INSERT INTO story_clusters DEFAULT VALUES")
    old = add_article(db, "old", published_at="2026-11-20T08:00:00Z", cluster_id=1)
    new = add_article(db, "new", published_at="2026-11-21T08:00:00Z", cluster_id=1)
    alone = add_article(db, "alone", published_at="2026-11-01T08:00:00Z")
    representatives = {row[0] for row in db.execute("SELECT article_id FROM v_article_representative")}
    assert representatives == {new, alone}
    assert old not in representatives
    # « ne jamais perdre un article » : l'ancien doublon est toujours en base
    assert db.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 3


def test_effective_view_follows_ai_then_manual_override(db):
    article_id = add_article(db, "h1")
    add_eval(db, article_id, daily=0, relevant=1, category_key="quantum_physics")
    row = db.execute("SELECT * FROM v_article_effective WHERE article_id = ?", (article_id,)).fetchone()
    assert (row["relevant"], row["daily"], row["category_key"], row["has_override"]) == (1, 0, "quantum_physics", 0)

    db.execute("INSERT INTO article_overrides (article_id, daily, category_key) VALUES (?, 1, 'mathematics')", (article_id,))
    row = db.execute("SELECT * FROM v_article_effective WHERE article_id = ?", (article_id,)).fetchone()
    assert (row["daily"], row["category_key"], row["has_override"]) == (1, "mathematics", 1)


def test_daily_implies_relevant(db):
    article_id = add_article(db, "h1")
    add_eval(db, article_id, daily=1, relevant=0)
    row = db.execute("SELECT relevant, daily FROM v_article_effective WHERE article_id = ?", (article_id,)).fetchone()
    assert (row["relevant"], row["daily"]) == (1, 1)


def test_reevaluation_keeps_manual_decisions_and_state(db):
    article_id = add_article(db, "h1")
    add_eval(db, article_id)
    db.execute("INSERT INTO article_overrides (article_id, relevant) VALUES (?, 0)", (article_id,))
    db.execute("INSERT INTO article_state (article_id, is_read, is_favorite) VALUES (?, 1, 1)", (article_id,))
    db.execute("UPDATE ai_evaluations SET is_current = 0")
    add_eval(db, article_id, relevant=1, relevance_score=9)
    row = db.execute("SELECT relevant, is_read, is_favorite FROM v_article_effective WHERE article_id = ?", (article_id,)).fetchone()
    assert (row["relevant"], row["is_read"], row["is_favorite"]) == (0, 1, 1)


def test_unevaluated_article_is_visible_with_defaults(db):
    article_id = add_article(db, "h1")
    row = db.execute("SELECT * FROM v_article_effective WHERE article_id = ?", (article_id,)).fetchone()
    assert (row["relevant"], row["daily"], row["is_read"]) == (0, 0, 0)  # reste dans FEED


def test_full_text_search_follows_inserts_updates_deletes(db):
    article_id = add_article(db, "h1", title="Intrication quantique", description="Résultat expérimental")
    search = "SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?"
    assert [r[0] for r in db.execute(search, ("intrication",))] == [article_id]
    # recherche insensible aux accents et à la casse
    assert [r[0] for r in db.execute(search, ("EXPERIMENTAL",))] == [article_id]
    assert [r[0] for r in db.execute(search, ("resultat",))] == [article_id]
    db.execute("UPDATE articles SET title = 'Trou noir' WHERE id = ?", (article_id,))
    assert [r[0] for r in db.execute(search, ("intrication",))] == []
    assert [r[0] for r in db.execute(search, ("noir",))] == [article_id]
    db.execute("DELETE FROM articles WHERE id = ?", (article_id,))
    assert [r[0] for r in db.execute(search, ("noir",))] == []


def test_daily_issue_snapshot_is_independent_of_later_evaluations(db):
    article_id = add_article(db, "h1")
    add_eval(db, article_id, reason="raison du jour")
    db.execute("INSERT INTO daily_issues (issue_date) VALUES ('2026-11-23')")
    db.execute(
        "INSERT INTO daily_issue_items (issue_id, article_id, section, rank, reason_snapshot)"
        " VALUES (1, ?, 'physics_mathematics', 1, 'raison du jour')", (article_id,))
    db.execute("UPDATE ai_evaluations SET is_current = 0")
    add_eval(db, article_id, reason="nouvelle raison", daily=0)
    snapshot = db.execute("SELECT reason_snapshot, section FROM daily_issue_items").fetchone()
    assert (snapshot["reason_snapshot"], snapshot["section"]) == ("raison du jour", "physics_mathematics")


def test_issue_section_must_be_valid(db):
    article_id = add_article(db, "h1")
    db.execute("INSERT INTO daily_issues (issue_date) VALUES ('2026-11-23')")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO daily_issue_items (issue_id, article_id, section, rank) VALUES (1, ?, 'sport', 1)", (article_id,))


def test_one_issue_revision_per_date(db):
    db.execute("INSERT INTO daily_issues (issue_date, revision) VALUES ('2026-11-23', 1)")
    db.execute("INSERT INTO daily_issues (issue_date, revision) VALUES ('2026-11-23', 2)")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO daily_issues (issue_date, revision) VALUES ('2026-11-23', 2)")
