"""Cycle de vie d'une exécution (table ``pipeline_runs``) : étape, fin, remarque."""
from __future__ import annotations

import sqlite3

from app.core.timeutil import utc_now_iso


def set_stage(connection: sqlite3.Connection, run_id: int, stage: str) -> None:
    connection.execute("UPDATE pipeline_runs SET stage = ? WHERE id = ?", (stage, run_id))
    connection.commit()


def finish_run(
    connection: sqlite3.Connection, run_id: int, status: str, error: str | None = None, note: str | None = None
) -> None:
    """Clôt l'exécution. ``error`` = cause d'un échec ; ``note`` = remarque non fatale (ex. évaluation ignorée)."""
    if status not in ("succeeded", "failed", "cancelled"):
        raise ValueError(f"statut final invalide : {status!r}")
    connection.execute(
        "UPDATE pipeline_runs SET status = ?, stage = 'done', finished_at = ?, error = ?, note = ? WHERE id = ?",
        (status, utc_now_iso(), error, note, run_id),
    )
    connection.commit()
