"""Synchronise la table ``categories`` avec config/categories.toml."""
from __future__ import annotations

import sqlite3
from typing import Any


def sync_categories(connection: sqlite3.Connection, categories: list[dict[str, Any]]) -> None:
    """Insère ou met à jour les catégories (la config fait foi).

    Les catégories retirées du fichier ne sont pas supprimées : des articles
    peuvent encore y faire référence.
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
    """Amorce les dossiers et les sources depuis config/sources.toml.

    N'insère que ce qui manque (clé : ``feed_url``) : une source existante n'est jamais
    modifiée ni réactivée, car l'utilisateur peut l'avoir désactivée ou archivée depuis
    l'interface. Retourne le nombre de sources ajoutées.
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
            if row is None:  # dossier non listé dans `folders` : on le crée à la fin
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
