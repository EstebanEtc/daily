"""Connexion SQLite avec les réglages recommandés pour DAILY."""
from __future__ import annotations

import sqlite3
from pathlib import Path


def connect(db_path: Path | str, check_same_thread: bool = True) -> sqlite3.Connection:
    """Ouvre une connexion SQLite.

    - WAL : lectures (interface) et écritures (pipeline) simultanées sans blocage.
    - foreign_keys : SQLite ne vérifie pas les clés étrangères sans cette option.
    - busy_timeout : attend 5 s au lieu d'échouer si la base est momentanément verrouillée.
    - row_factory : accès aux colonnes par nom.
    - check_same_thread=False : pour l'API, où FastAPI peut exécuter la dépendance et la route dans des threads
      différents. Chaque connexion n'est utilisée que par UNE requête à la fois : jamais partagée entre requêtes.
    """
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, check_same_thread=check_same_thread)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    if str(db_path) != ":memory:":
        connection.execute("PRAGMA journal_mode = WAL")
    return connection
