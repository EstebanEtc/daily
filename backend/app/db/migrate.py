"""Migrations SQL minimalistes.

Les fichiers ``migrations/NNNN_nom.sql`` sont appliqués dans l'ordre. La version
courante est stockée dans ``PRAGMA user_version`` (pas de table supplémentaire).
Pour modifier le schéma plus tard : ajouter un NOUVEAU fichier, ne jamais éditer
une migration déjà appliquée.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_FILENAME = re.compile(r"^(\d{4})_.+\.sql$")


def _available_migrations(directory: Path) -> list[tuple[int, Path]]:
    found = []
    for path in sorted(directory.glob("*.sql")):
        match = _FILENAME.match(path.name)
        if match:
            found.append((int(match.group(1)), path))
    return found


def current_version(connection: sqlite3.Connection) -> int:
    return connection.execute("PRAGMA user_version").fetchone()[0]


def migrate(connection: sqlite3.Connection, directory: Path = MIGRATIONS_DIR) -> int:
    """Applique les migrations manquantes. Retourne la version finale du schéma."""
    version = current_version(connection)
    for number, path in _available_migrations(directory):
        if number <= version:
            continue
        # Une migration = une transaction : en cas d'erreur, rien n'est appliqué
        # (le DDL de SQLite est transactionnel) et la version reste inchangée.
        script = path.read_text(encoding="utf-8")
        try:
            connection.executescript(
                f"BEGIN;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;"
            )
        except sqlite3.Error:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        version = number
    return version
