#!/usr/bin/env python3
"""Generate today's DAILY issue (frozen DB snapshot + standalone JS-free HTML newspaper).

Usage (virtual environment active):
    python scripts/generate_daily.py              # generate and save today's issue
    python scripts/generate_daily.py --dry-run    # show selection without writing anything
    python scripts/generate_daily.py --date 2026-12-05
"""
import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import load_categories, load_settings, resolve_path  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.migrate import migrate  # noqa: E402
from app.db.seed import sync_categories  # noqa: E402
from app.export.icloud import configured_icloud_dir, export_issue_to_icloud  # noqa: E402
from app.journal.archive import generate_daily_issue  # noqa: E402
from app.selection.daily import local_issue_date, select_daily_candidates  # noqa: E402
from app.selection.thresholds import apply_thresholds, thresholds_from  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate today's DAILY issue (Recap).")
    parser.add_argument("--date", help="issue date (YYYY-MM-DD, default: today)")
    parser.add_argument("--dry-run", action="store_true", help="show selection without saving or writing HTML")
    arguments = parser.parse_args()

    issue_date = arguments.date or local_issue_date()
    try:
        date.fromisoformat(issue_date)
    except ValueError:
        print(f"✗ Invalid date: {issue_date!r} (expected: YYYY-MM-DD)")
        return 1

    settings = load_settings()
    connection = connect(resolve_path(settings["paths"]["database"]))
    try:
        migrate(connection)
        sync_categories(connection, load_categories())
        apply_thresholds(connection, *thresholds_from(settings))

        if arguments.dry_run:
            selection = select_daily_candidates(connection, settings, issue_date=issue_date)
            print(f"DAILY preview for {selection.issue_date}: {selection.total_items} article(s)")
            for section in selection.sections:
                print(f"\n[{section.label}] ({len(section.items)})")
                for idx, item in enumerate(section.items, start=1):
                    imp = f"imp={item.importance_score}" if item.importance_score is not None else "manual"
                    print(f"  {idx}. ({imp}) {item.title}")
            return 0

        issue = generate_daily_issue(connection, settings, issue_date=issue_date)
        if issue is None:
            print(f"No articles selected for DAILY on {issue_date}.")
            return 0

        total = sum(len(section["items"]) for section in issue["sections"])
        archive_dir = resolve_path(settings["paths"]["archive_dir"])
        print(f"✓ Recap for {issue['issue_date']} (revision {issue['revision']}): {total} article(s)")
        print(f"  HTML: {archive_dir / issue['html_path']}")
        outcome = export_issue_to_icloud(connection, issue["id"], settings)
        if outcome.exported:
            icloud_dir = configured_icloud_dir(settings)
            print(f"  iCloud: {icloud_dir / outcome.exported_path}")
        elif outcome.configured and outcome.error:
            print(f"  ⚠ iCloud export failed: {outcome.error}")
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
