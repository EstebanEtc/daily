"""Écriture des articles collectés dans SQLite (insertion, mise à jour, liens, doublons)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from app.collector.normalize import NormalizedArticle
from app.pipeline.dedup import assign_title_cluster


@dataclass
class StoreStats:
    created: int = 0    # nouveaux articles
    updated: int = 0    # article déjà connu dont le titre/la description a changé dans le flux
    linked: int = 0     # article déjà connu, vu pour la première fois dans CETTE source
    unchanged: int = 0  # déjà connu, rien de nouveau
    clustered: int = 0  # articles rattachés à un sujet existant (même titre qu'un autre article)


_UPDATABLE_FIELDS = ("title", "description", "author", "image_url")


def _link_source(connection: sqlite3.Connection, article_id: int, source_id: int, guid: str | None) -> bool:
    """Relie l'article à la source. Retourne True si le lien est nouveau."""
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
    """Enregistre les articles d'un flux. L'appelant gère la transaction (commit/rollback).

    Règles :
    - Un article est identifié par le hash de son URL canonique : jamais deux lignes pour le même article,
      même s'il apparaît dans plusieurs flux (on ajoute alors un lien dans ``article_sources``).
    - Si le flux corrige le titre ou la description d'un article connu, on met à jour la ligne.
      Une valeur absente du flux n'efface jamais une valeur existante.
    - La date de parution déjà enregistrée n'est jamais modifiée (un flux qui « rafraîchit » ses dates
      ne doit pas faire passer un vieil article pour le dernier paru).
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
