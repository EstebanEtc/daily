"""The "relevant" and "important" decisions are COMPUTED by the app from scores and thresholds.

Never from the model's booleans (poorly calibrated). Changing a threshold in settings.toml therefore
applies to all existing evaluations without calling the model again: see ``apply_thresholds``.
"""
from __future__ import annotations

import sqlite3


def flags_for(relevance_score: int, importance_score: int, relevance_min: int, importance_min: int) -> tuple[bool, bool]:
    """Return ``(relevant, daily)``. Any article selected for DAILY is always relevant."""
    daily = importance_score >= importance_min
    return (relevance_score >= relevance_min or daily), daily


def thresholds_from(settings: dict) -> tuple[int, int]:
    selection = settings["selection"]
    return selection["relevance_min_for_discover"], selection["importance_min_for_daily"]


def apply_thresholds(connection: sqlite3.Connection, relevance_min: int, importance_min: int) -> int:
    """Recompute ``relevant`` and ``daily`` for CURRENT evaluations. Return the number of updated rows.

    History (superseded evaluations) is left untouched: it preserves the decisions made at the time.
    """
    cursor = connection.execute(
        """
        UPDATE ai_evaluations
        SET daily = (importance_score >= :imp),
            relevant = (relevance_score >= :rel OR importance_score >= :imp)
        WHERE status = 'ok' AND is_current = 1
          AND (daily IS NOT (importance_score >= :imp)
               OR relevant IS NOT (relevance_score >= :rel OR importance_score >= :imp))
        """,
        {"rel": relevance_min, "imp": importance_min},
    )
    connection.commit()
    return cursor.rowcount
