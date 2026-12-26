"""Backward-compatible re-exports of shared SQL query helpers (moved to ``app.db.queries``)."""
from app.db.queries import (
    SORT_KEY,
    _UNREAD_REPRESENTATIVE,
    article_evaluation,
    favorites_count,
    hydrate_articles,
    sources_of,
    total_unread,
    unread_by_folder,
    unread_by_source,
)

__all__ = [
    "SORT_KEY",
    "_UNREAD_REPRESENTATIVE",
    "article_evaluation",
    "favorites_count",
    "hydrate_articles",
    "sources_of",
    "total_unread",
    "unread_by_folder",
    "unread_by_source",
]
