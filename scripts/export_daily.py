#!/usr/bin/env python3
"""Synchronise les journaux DAILY archivés et index.html vers le dossier iCloud configuré.

Usage (environnement virtuel actif) :
    python scripts/export_daily.py           # copie tous les numéros + index.html vers [export] icloud_dir
    python scripts/export_daily.py --check   # vérifie uniquement le chemin iCloud configuré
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
    parser = argparse.ArgumentParser(description="Exporte les journaux DAILY vers iCloud Drive.")
    parser.add_argument("--check", action="store_true", help="vérifie seulement la configuration iCloud")
    arguments = parser.parse_args()

    settings = load_settings()
    icloud_dir = configured_icloud_dir(settings)
    if icloud_dir is None:
        print("✗ [export] icloud_dir n'est pas configuré (ajoutez-le dans config/settings.local.toml).")
        return 1

    if arguments.check:
        exists = icloud_dir.exists()
        print(f"Dossier iCloud configuré : {icloud_dir} ({'existant' if exists else 'sera créé au premier export'})")
        return 0

    connection = connect(resolve_path(settings["paths"]["database"]))
    try:
        migrate(connection)
        copied, error = export_all_to_icloud(connection, settings)
        if error:
            print(f"✗ Export interrompu ({copied} fichier(s) copié(s)) : {error}")
            return 1
        print(f"✓ {copied} numéro(s) et index.html exportés vers {icloud_dir}")
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
