"""Editorial profile: config/profile.md, versioned in the database on every change."""
from __future__ import annotations

import sqlite3


def sync_profile(connection: sqlite3.Connection, text: str) -> int:
    """Return the active profile version; create a new one if the text changed since last time.

    Each evaluation records the profile version used: editing your profile therefore makes previous
    evaluations stale (they will be re-run) without ever erasing their history.
    """
    content = text.strip()
    active = connection.execute("SELECT version, content FROM editorial_profiles WHERE is_active = 1").fetchone()
    if active is not None and active["content"] == content:
        return active["version"]
    started_tx = not connection.in_transaction
    if started_tx:
        connection.execute("BEGIN IMMEDIATE")
    try:
        active = connection.execute("SELECT version, content FROM editorial_profiles WHERE is_active = 1").fetchone()
        if active is not None and active["content"] == content:
            if started_tx:
                connection.commit()
            return active["version"]
        version = connection.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM editorial_profiles").fetchone()[0]
        connection.execute("UPDATE editorial_profiles SET is_active = 0")
        connection.execute(
            "INSERT INTO editorial_profiles (version, content, is_active) VALUES (?, ?, 1)", (version, content)
        )
        connection.commit()
        return version
    except BaseException:
        if started_tx and connection.in_transaction:
            connection.rollback()
        raise
