#!/usr/bin/env python3
"""Create / migrate the SQLite database and sync categories.

Usage (from project root, virtual environment active):
    python scripts/init_db.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import load_categories, load_settings, resolve_path  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.migrate import migrate  # noqa: E402
from app.db.seed import sync_categories  # noqa: E402


def main() -> None:
    settings = load_settings()
    db_path = resolve_path(settings["paths"]["database"])
    connection = connect(db_path)
    try:
        version = migrate(connection)
        sync_categories(connection, load_categories())
        count = connection.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    finally:
        connection.close()
    print(f"Database: {db_path}")
    print(f"Schema at version {version}; {count} categories synced.")


if __name__ == "__main__":
    main()
