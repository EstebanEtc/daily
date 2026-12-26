"""Minimalist SQL migrations.

Files ``migrations/NNNN_name.sql`` are applied in order. The current schema version
is stored in ``PRAGMA user_version`` (no extra table). To change the schema later,
add a NEW file — never edit an already-applied migration.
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
    """Apply any missing migrations. Returns the final schema version."""
    version = current_version(connection)
    for number, path in _available_migrations(directory):
        if number <= version:
            continue
        # One migration = one transaction: on error, nothing is applied
        # (SQLite DDL is transactional) and user_version remains unchanged.
        script = path.read_text(encoding="utf-8")
        try:
            connection.executescript(
                f"BEGIN IMMEDIATE;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;"
            )
        except sqlite3.Error:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        version = number
    return version
