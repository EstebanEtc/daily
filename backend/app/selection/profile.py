"""Profil éditorial : config/profile.md, versionné dans la base à chaque modification."""
from __future__ import annotations

import sqlite3


def sync_profile(connection: sqlite3.Connection, text: str) -> int:
    """Retourne la version active du profil ; en crée une nouvelle si le texte a changé depuis la dernière fois.

    Chaque évaluation enregistre la version du profil utilisée : modifier votre profil rend donc les évaluations
    précédentes périmées (elles seront refaites), sans jamais effacer leur historique.
    """
    content = text.strip()
    active = connection.execute("SELECT version, content FROM editorial_profiles WHERE is_active = 1").fetchone()
    if active is not None and active["content"] == content:
        return active["version"]
    version = connection.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM editorial_profiles").fetchone()[0]
    connection.execute("UPDATE editorial_profiles SET is_active = 0")
    connection.execute(
        "INSERT INTO editorial_profiles (version, content, is_active) VALUES (?, ?, 1)", (version, content)
    )
    connection.commit()
    return version
