"""Requêtes SQL partagées par plusieurs routes."""
from __future__ import annotations

import sqlite3

# Date de référence d'un article : parution, ou à défaut première vue.
SORT_KEY = "COALESCE(a.published_at, a.first_seen_at)"

_UNREAD_REPRESENTATIVE = (
    "COALESCE(s.is_read, 0) = 0 AND a.id IN (SELECT article_id FROM v_article_representative)"
)


def unread_by_source(connection: sqlite3.Connection) -> dict[int, int]:
    rows = connection.execute(
        f"""SELECT x.source_id AS key, COUNT(DISTINCT a.id) AS n
            FROM article_sources x JOIN articles a ON a.id = x.article_id
            LEFT JOIN article_state s ON s.article_id = a.id
            WHERE {_UNREAD_REPRESENTATIVE} GROUP BY x.source_id"""
    ).fetchall()
    return {row["key"]: row["n"] for row in rows}


def unread_by_folder(connection: sqlite3.Connection) -> dict[int, int]:
    rows = connection.execute(
        f"""SELECT src.folder_id AS key, COUNT(DISTINCT a.id) AS n
            FROM article_sources x JOIN sources src ON src.id = x.source_id
            JOIN articles a ON a.id = x.article_id
            LEFT JOIN article_state s ON s.article_id = a.id
            WHERE src.folder_id IS NOT NULL AND {_UNREAD_REPRESENTATIVE} GROUP BY src.folder_id"""
    ).fetchall()
    return {row["key"]: row["n"] for row in rows}


def total_unread(connection: sqlite3.Connection) -> int:
    return connection.execute(
        f"SELECT COUNT(*) FROM articles a LEFT JOIN article_state s ON s.article_id = a.id WHERE {_UNREAD_REPRESENTATIVE}"
    ).fetchone()[0]


def favorites_count(connection: sqlite3.Connection) -> int:
    return connection.execute("SELECT COUNT(*) FROM article_state WHERE is_favorite = 1").fetchone()[0]


def sources_of(connection: sqlite3.Connection, article_ids: list[int]) -> dict[int, list[dict]]:
    """Sources qui ont publié chacun des articles."""
    if not article_ids:
        return {}
    marks = ",".join("?" for _ in article_ids)
    rows = connection.execute(
        f"""SELECT x.article_id, s.id, s.name FROM article_sources x JOIN sources s ON s.id = x.source_id
            WHERE x.article_id IN ({marks}) ORDER BY s.id""",
        article_ids,
    ).fetchall()
    result: dict[int, list[dict]] = {article_id: [] for article_id in article_ids}
    for row in rows:
        result[row["article_id"]].append({"id": row["id"], "name": row["name"]})
    return result


def hydrate_articles(connection: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict]:
    """Complète des lignes d'articles avec leurs sources et le nombre de doublons de sujet."""
    ids = [row["id"] for row in rows]
    sources = sources_of(connection, ids)
    cluster_ids = sorted({row["cluster_id"] for row in rows if row["cluster_id"] is not None})
    sizes: dict[int, int] = {}
    if cluster_ids:
        marks = ",".join("?" for _ in cluster_ids)
        sizes = {
            row["cluster_id"]: row["n"]
            for row in connection.execute(
                f"SELECT cluster_id, COUNT(*) AS n FROM articles WHERE cluster_id IN ({marks}) GROUP BY cluster_id",
                cluster_ids,
            )
        }
    return [
        {
            "id": row["id"], "title": row["title"], "description": row["description"],
            "url": row["canonical_url"], "published_at": row["published_at"],
            "first_seen_at": row["first_seen_at"], "image_url": row["image_url"], "author": row["author"],
            "language": row["language"], "sources": sources[row["id"]],
            "is_read": bool(row["is_read"]), "is_favorite": bool(row["is_favorite"]),
            "cluster_id": row["cluster_id"],
            "duplicates_count": max(sizes.get(row["cluster_id"], 1) - 1, 0) if row["cluster_id"] else 0,
        }
        for row in rows
    ]


def article_evaluation(connection: sqlite3.Connection, article_id: int) -> dict:
    """Décision effective d'un article (manuelle > IA), avec le détail de l'IA, de la décision manuelle et du préfiltre."""
    effective = connection.execute(
        """SELECT v.relevant, v.daily, v.category_key, c.label AS category_label, c.daily_section
           FROM v_article_effective v LEFT JOIN categories c ON c.key = v.category_key WHERE v.article_id = ?""",
        (article_id,),
    ).fetchone()
    ai = connection.execute(
        "SELECT * FROM ai_evaluations WHERE article_id = ? AND is_current = 1 AND status = 'ok'", (article_id,)
    ).fetchone()
    override = connection.execute("SELECT * FROM article_overrides WHERE article_id = ?", (article_id,)).fetchone()
    article = connection.execute("SELECT prefilter_status, prefilter_reason FROM articles WHERE id = ?", (article_id,)).fetchone()

    def maybe_bool(value):
        return None if value is None else bool(value)

    return {
        "relevant": bool(effective["relevant"]), "daily": bool(effective["daily"]),
        "category_key": effective["category_key"], "category_label": effective["category_label"],
        "daily_section": effective["daily_section"],
        "ai": None if ai is None else {
            "category_key": ai["category_key"], "relevance_score": ai["relevance_score"],
            "importance_score": ai["importance_score"], "relevant": bool(ai["relevant"]), "daily": bool(ai["daily"]),
            "reason": ai["reason"], "model": ai["model"], "prompt_version": ai["prompt_version"], "evaluated_at": ai["created_at"],
        },
        "override": None if override is None else {
            "relevant": maybe_bool(override["relevant"]), "daily": maybe_bool(override["daily"]),
            "category_key": override["category_key"], "updated_at": override["updated_at"],
        },
        "prefilter_status": article["prefilter_status"], "prefilter_reason": article["prefilter_reason"],
    }
