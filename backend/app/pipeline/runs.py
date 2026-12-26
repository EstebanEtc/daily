"""Lifecycle helpers for a pipeline run (``pipeline_runs`` table): stage, completion, note."""
from __future__ import annotations

import sqlite3

from app.core.timeutil import utc_now_iso


def set_stage(connection: sqlite3.Connection, run_id: int, stage: str) -> None:
    connection.execute("UPDATE pipeline_runs SET stage = ? WHERE id = ?", (stage, run_id))
    connection.commit()


def finish_run(
    connection: sqlite3.Connection, run_id: int, status: str, error: str | None = None, note: str | None = None
) -> None:
    """Close the run. ``error`` = failure cause; ``note`` = non-fatal remark (e.g., evaluation skipped)."""
    if status not in ("succeeded", "failed", "cancelled"):
        raise ValueError(f"invalid final status: {status!r}")
    connection.execute(
        "UPDATE pipeline_runs SET status = ?, stage = 'done', finished_at = ?, error = ?, note = ? WHERE id = ?",
        (status, utc_now_iso(), error, note, run_id),
    )
    connection.commit()
