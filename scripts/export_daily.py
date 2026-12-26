#!/usr/bin/env python3
"""Sync archived DAILY issues and index.html to the configured iCloud folder.

Usage (virtual environment active):
    python scripts/export_daily.py           # copy all issues + index.html to [export] icloud_dir
    python scripts/export_daily.py --check   # only check the configured iCloud path
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import load_settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.migrate import migrate  # noqa: E402
from app.export.icloud import configured_icloud_dir, export_all_to_icloud  # noqa: E402
from app.core.config import resolve_path  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Export DAILY issues to iCloud Drive.")
    parser.add_argument("--check", action="store_true", help="only check the iCloud configuration")
    arguments = parser.parse_args()

    settings = load_settings()
    icloud_dir = configured_icloud_dir(settings)
    if icloud_dir is None:
        print("✗ [export] icloud_dir is not configured (add it in config/settings.local.toml).")
        return 1

    if arguments.check:
        exists = icloud_dir.exists()
        print(f"Configured iCloud folder: {icloud_dir} ({'exists' if exists else 'will be created on first export'})")
        return 0

    connection = connect(resolve_path(settings["paths"]["database"]))
    try:
        migrate(connection)
        copied, error = export_all_to_icloud(connection, settings)
        if error:
            print(f"✗ Export interrupted ({copied} file(s) copied): {error}")
            return 1
        print(f"✓ {copied} issue(s) and index.html exported to {icloud_dir}")
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
