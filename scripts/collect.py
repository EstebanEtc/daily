#!/usr/bin/env python3
"""Lance une collecte : télécharge les flux des sources actives et enregistre les articles.

Prépare aussi la base si besoin (migrations, catégories, sources initiales).

Usage (environnement virtuel actif) :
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

SYMBOLS = {"ok": "✓", "not_modified": "=", "error": "✗"}


def main() -> int:
    settings = load_settings()
    connection = connect(resolve_path(settings["paths"]["database"]))
    migrate(connection)
    sync_categories(connection, load_categories())
    sources = load_sources()
    added = sync_sources(connection, sources["folders"], sources["sources"])
    if added:
        print(f"{added} source(s) initiale(s) ajoutée(s).")

    with make_client(settings["collector"]) as client:
        report = collect_all(connection, client, settings)

    print(f"\nCollecte n°{report.run_id}\n")
    for item in report.sources:
        counts = (
            f"+{item.stats.created} nouveaux"
            + (f", {item.stats.updated} mis à jour" if item.stats.updated else "")
            + (f", {item.stats.linked} liés" if item.stats.linked else "")
            + (f", {item.stats.clustered} regroupés" if item.stats.clustered else "")
            + f" ({item.entries} entrées)"
        )
        detail = counts if item.status == "ok" else ("inchangé" if item.status == "not_modified" else "")
        print(f" {SYMBOLS[item.status]} {item.name:<26} {detail}  {item.duration_ms / 1000:.1f} s")
        if item.message:
            print(f"     ! {item.message}")

    total = connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"\n{report.articles_new} nouvel(s) article(s) ; {report.feeds_failed} flux en échec ; {total} articles en base.")
    return 1 if report.status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
