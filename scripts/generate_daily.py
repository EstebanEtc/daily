#!/usr/bin/env python3
"""Génère le numéro DAILY du jour (instantané figé en base + journal HTML autonome sans JS).

Usage (environnement virtuel actif) :
    python scripts/generate_daily.py              # génère et enregistre le numéro du jour
    python scripts/generate_daily.py --dry-run    # affiche la sélection sans rien écrire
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
    parser = argparse.ArgumentParser(description="Génère le numéro DAILY (Récap) du jour.")
    parser.add_argument("--date", help="date du numéro (AAAA-MM-JJ, défaut : aujourd'hui)")
    parser.add_argument("--dry-run", action="store_true", help="affiche la sélection sans enregistrer ni écrire de HTML")
    arguments = parser.parse_args()

    issue_date = arguments.date or local_issue_date()
    try:
        date.fromisoformat(issue_date)
    except ValueError:
        print(f"✗ Date invalide : {issue_date!r} (attendu : AAAA-MM-JJ)")
        return 1

    settings = load_settings()
    connection = connect(resolve_path(settings["paths"]["database"]))
    try:
        migrate(connection)
        sync_categories(connection, load_categories())
        apply_thresholds(connection, *thresholds_from(settings))

        if arguments.dry_run:
            selection = select_daily_candidates(connection, settings, issue_date=issue_date)
            print(f"Aperçu DAILY du {selection.issue_date} : {selection.total_items} article(s)")
            for section in selection.sections:
                print(f"\n[{section.label}] ({len(section.items)})")
                for idx, item in enumerate(section.items, start=1):
                    imp = f"imp={item.importance_score}" if item.importance_score is not None else "manuel"
                    print(f"  {idx}. ({imp}) {item.title}")
            return 0

        issue = generate_daily_issue(connection, settings, issue_date=issue_date)
        if issue is None:
            print(f"Aucun article retenu pour DAILY le {issue_date}.")
            return 0

        total = sum(len(section["items"]) for section in issue["sections"])
        archive_dir = resolve_path(settings["paths"]["archive_dir"])
        print(f"✓ Récap du {issue['issue_date']} (révision {issue['revision']}) : {total} article(s)")
        print(f"  HTML : {archive_dir / issue['html_path']}")
        outcome = export_issue_to_icloud(connection, issue["id"], settings)
        if outcome.exported:
            icloud_dir = configured_icloud_dir(settings)
            print(f"  iCloud : {icloud_dir / outcome.exported_path}")
        elif outcome.configured and outcome.error:
            print(f"  ⚠ Export iCloud impossible : {outcome.error}")
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
