#!/usr/bin/env python3
"""Run a fetch: download feeds from active sources and store articles.

Also prepares the database if needed (migrations, categories, initial sources).

Usage (virtual environment active):
    python scripts/collect.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.collector.fetch import make_client  # noqa: E402
from app.core.config import load_categories, load_settings, load_sources, resolve_path  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.migrate import migrate  # noqa: E402
from app.db.seed import sync_categories, sync_sources  # noqa: E402
from app.pipeline.collect import collect_all  # noqa: E402
from app.pipeline.lock import PipelineFileLock  # noqa: E402

SYMBOLS = {"ok": "✓", "not_modified": "=", "error": "✗"}


def main() -> int:
    settings = load_settings()
    db_path = resolve_path(settings["paths"]["database"])
    lock = PipelineFileLock(db_path)
    if not lock.acquire():
        print("Another pipeline run is already in progress. Try again once it finishes.")
        return 1

    connection = None
    try:
        connection = connect(db_path)
        migrate(connection)
        sync_categories(connection, load_categories())
        sources = load_sources()
        added = sync_sources(connection, sources["folders"], sources["sources"])
        if added:
            print(f"{added} initial source(s) added.")

        with make_client(settings["collector"]) as client:
            report = collect_all(connection, client, settings)

        print(f"\nRun #{report.run_id}\n")
        for item in report.sources:
            counts = (
                f"+{item.stats.created} new"
                + (f", {item.stats.updated} updated" if item.stats.updated else "")
                + (f", {item.stats.linked} linked" if item.stats.linked else "")
                + (f", {item.stats.clustered} clustered" if item.stats.clustered else "")
                + f" ({item.entries} entries)"
            )
            detail = counts if item.status == "ok" else ("unchanged" if item.status == "not_modified" else "")
            print(f" {SYMBOLS[item.status]} {item.name:<26} {detail}  {item.duration_ms / 1000:.1f} s")
            if item.message:
                print(f"     ! {item.message}")

        total = connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        print(f"\n{report.articles_new} new article(s); {report.feeds_failed} failed feed(s); {total} articles in database.")
        return 1 if report.status == "failed" else 0
    finally:
        if connection is not None:
            connection.close()
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
