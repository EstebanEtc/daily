"""Title deduplication (level 2): groups articles covering the same story.

Level 1 (same canonical URL = same article) is enforced on insert by the unique key
``articles.url_hash``. Here we handle "different URLs, same title" or very similar
titles (``title_similarity_threshold``).

Nothing is deleted: articles on the same story share a ``cluster_id``, and the most
recently published one acts as the representative (``v_article_representative`` view).
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from app.collector.normalize import word_count
from app.core.timeutil import ISO_FORMAT, parse_iso


def _moment(row: sqlite3.Row) -> datetime:
    """Publication date, or first-seen date as fallback."""
    return parse_iso(row["published_at"] or row["first_seen_at"])


def assign_title_cluster(
    connection: sqlite3.Connection,
    article_id: int,
    min_words: int,
    window_hours: float,
    similarity_threshold: float = 0.85,
) -> bool:
    """Cluster the article with others sharing an identical or very similar title within ``window_hours``.

    Safeguards against false merges: titles shorter than ``min_words`` are never used
    (generic headlines like "Live" or "Morning briefing"), and articles too far apart
    in time are not linked (recurring columns).

    Returns True if the article was attached to a story cluster.
    """
    article = connection.execute(
        "SELECT id, title_key, published_at, first_seen_at, cluster_id FROM articles WHERE id = ?",
        (article_id,),
    ).fetchone()
    key = article["title_key"]
    if not key or word_count(key) < min_words:
        return False

    window = timedelta(hours=window_hours)
    moment = _moment(article)

    exact_candidates = connection.execute(
        "SELECT id, cluster_id, published_at, first_seen_at FROM articles WHERE title_key = ? AND id != ?",
        (key, article_id),
    ).fetchall()
    matches = [row for row in exact_candidates if abs(moment - _moment(row)) <= window]
    method, score = "title_exact", 1.0

    if not matches and 0 < similarity_threshold < 1.0:
        since_iso = (moment - window).strftime(ISO_FORMAT)
        until_iso = (moment + window).strftime(ISO_FORMAT)
        nearby = connection.execute(
            """SELECT id, title_key, cluster_id, published_at, first_seen_at
               FROM articles
               WHERE id != ? AND title_key IS NOT NULL
                 AND COALESCE(published_at, first_seen_at) BETWEEN ? AND ?""",
            (article_id, since_iso, until_iso),
        ).fetchall()
        similar: list[sqlite3.Row] = []
        best_ratio = 0.0
        for row in nearby:
            other_key = row["title_key"]
            if word_count(other_key) < min_words:
                continue
            if re.findall(r"\d+", key) != re.findall(r"\d+", other_key):
                continue
            if abs(moment - _moment(row)) > window:
                continue
            ratio = SequenceMatcher(None, key, other_key).ratio()
            if ratio >= similarity_threshold:
                similar.append(row)
                best_ratio = max(best_ratio, ratio)
        if similar:
            matches = similar
            method, score = "title_similar", round(best_ratio, 3)

    if not matches:
        return False

    existing_clusters = {row["cluster_id"] for row in matches if row["cluster_id"] is not None}
    if article["cluster_id"] is not None:
        existing_clusters.add(article["cluster_id"])

    if existing_clusters:
        target = min(existing_clusters)
        for other in existing_clusters - {target}:  # two clusters turned out to be the same story: merge them
            connection.execute("UPDATE articles SET cluster_id = ? WHERE cluster_id = ?", (target, other))
            connection.execute("DELETE FROM story_clusters WHERE id = ?", (other,))
    else:
        target = connection.execute("INSERT INTO story_clusters DEFAULT VALUES").lastrowid

    for member_id in [article_id] + [row["id"] for row in matches]:
        connection.execute(
            "UPDATE articles SET cluster_id = ?, dedup_method = ?, dedup_score = ?"
            " WHERE id = ? AND cluster_id IS NOT ?",
            (target, method, score, member_id, target),
        )
    return True
