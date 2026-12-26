"""Persist collected articles into SQLite (insert, update, source linking, dedup)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from app.collector.normalize import NormalizedArticle
from app.pipeline.dedup import assign_title_cluster


@dataclass
class StoreStats:
    created: int = 0    # new articles
    updated: int = 0    # already known article whose title/description changed in the feed
    linked: int = 0     # already known article, seen for the first time in THIS source
    unchanged: int = 0  # already known, nothing new
    clustered: int = 0  # articles attached to an existing topic (same title as another article)


_UPDATABLE_FIELDS = ("title", "description", "author", "image_url")


def _link_source(connection: sqlite3.Connection, article_id: int, source_id: int, guid: str | None) -> bool:
    """Link an article to a source. Returns True if the link was newly created."""
    cursor = connection.execute(
        "INSERT OR IGNORE INTO article_sources (article_id, source_id, guid) VALUES (?, ?, ?)",
        (article_id, source_id, guid),
    )
    return cursor.rowcount == 1


def store_articles(
    connection: sqlite3.Connection,
    source_id: int,
    articles: list[NormalizedArticle],
    dedup_settings: dict,
) -> StoreStats:
    """Save articles from a feed. The caller manages the transaction (commit/rollback).

    Rules:
    - An article is identified by the hash of its canonical URL: never two rows for the
      same article even across multiple feeds (a link is added in ``article_sources``).
    - If a feed revises the title or description of a known article, the row is updated.
      A missing value in the feed never erases an existing value.
    - An already-recorded publication date is never overwritten (a feed "refreshing" its
      dates must not make an old article look newly published).
    """
    stats = StoreStats()
    min_words = dedup_settings["title_min_words"]
    window_hours = dedup_settings["title_window_hours"]
    similarity = dedup_settings.get("title_similarity_threshold", 0.85)

    for article in articles:
        existing = connection.execute(
            "SELECT id, title, description, author, image_url, published_at, cluster_id"
            " FROM articles WHERE url_hash = ?",
            (article.url_hash,),
        ).fetchone()

        if existing is None:
            cursor = connection.execute(
                "INSERT INTO articles (url_hash, canonical_url, title, title_key, description, author,"
                " language, published_at, image_url) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    article.url_hash, article.canonical_url, article.title, article.title_key,
                    article.description, article.author, article.language, article.published_at,
                    article.image_url,
                ),
            )
            article_id = cursor.lastrowid
            _link_source(connection, article_id, source_id, article.guid)
            stats.created += 1
            if assign_title_cluster(connection, article_id, min_words, window_hours, similarity):
                stats.clustered += 1
            continue

        article_id = existing["id"]
        changes = {
            name: getattr(article, name)
            for name in _UPDATABLE_FIELDS
            if getattr(article, name) and getattr(article, name) != existing[name]
        }
        if "title" in changes:
            changes["title_key"] = article.title_key
        if existing["published_at"] is None and article.published_at:
            changes["published_at"] = article.published_at

        if changes:
            assignments = ", ".join(f"{name} = ?" for name in changes)
            connection.execute(
                f"UPDATE articles SET {assignments} WHERE id = ?", (*changes.values(), article_id)
            )
        newly_linked = _link_source(connection, article_id, source_id, article.guid)

        if changes:
            stats.updated += 1
        elif newly_linked:
            stats.linked += 1
        else:
            stats.unchanged += 1

        if "title" in changes and existing["cluster_id"] is None:
            if assign_title_cluster(connection, article_id, min_words, window_hours, similarity):
                stats.clustered += 1
    return stats
