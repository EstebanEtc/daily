"""Sync the ``categories`` and ``sources`` tables with config files."""
from __future__ import annotations

import sqlite3
from typing import Any


def sync_categories(connection: sqlite3.Connection, categories: list[dict[str, Any]]) -> None:
    """Insert or update categories (config is the source of truth).

    Categories removed from the file are not deleted because existing articles
    may still reference them.
    """
    connection.executemany(
        """
        INSERT INTO categories (key, label, position, daily_section)
        VALUES (:key, :label, :position, :daily_section)
        ON CONFLICT(key) DO UPDATE SET
            label = excluded.label,
            position = excluded.position,
            daily_section = excluded.daily_section
        """,
        [
            {
                "key": category["key"],
                "label": category["label"],
                "position": position,
                "daily_section": category.get("daily_section"),
            }
            for position, category in enumerate(categories)
        ],
    )
    connection.commit()


def sync_sources(
    connection: sqlite3.Connection, folders: list[str], sources: list[dict[str, Any]]
) -> int:
    """Seed folders and sources from config/sources.toml.

    Only inserts missing entries (keyed by ``feed_url``): an existing source is never
    modified or re-enabled, since the user may have disabled or archived it from the UI.
    Returns the number of added sources.
    """
    for position, name in enumerate(folders):
        connection.execute(
            "INSERT OR IGNORE INTO folders (name, position) VALUES (?, ?)", (name, position)
        )
    added = 0
    for source in sources:
        folder_id = None
        if source.get("folder"):
            row = connection.execute(
                "SELECT id FROM folders WHERE name = ?", (source["folder"],)
            ).fetchone()
            if row is None:  # folder not listed in `folders`: create it at the end
                cursor = connection.execute(
                    "INSERT INTO folders (name, position) VALUES (?, ?)",
                    (source["folder"], len(folders)),
                )
                folder_id = cursor.lastrowid
            else:
                folder_id = row["id"]
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO sources (name, feed_url, site_url, language, folder_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                source["name"],
                source["feed_url"],
                source.get("site_url"),
                source.get("language"),
                folder_id,
            ),
        )
        added += cursor.rowcount
    connection.commit()
    return added
