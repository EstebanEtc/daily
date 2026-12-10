"""Les décisions « pertinent » et « important » sont CALCULÉES par l'application à partir des scores et de seuils.

Jamais à partir des booléens du modèle (mal calibrés). Changer un seuil dans settings.toml s'applique donc à toutes les
évaluations existantes, sans rappeler le modèle : voir ``apply_thresholds``.
"""
from __future__ import annotations

import sqlite3


def flags_for(relevance_score: int, importance_score: int, relevance_min: int, importance_min: int) -> tuple[bool, bool]:
    """Retourne ``(relevant, daily)``. Un article retenu pour DAILY est toujours pertinent."""
    daily = importance_score >= importance_min
    return (relevance_score >= relevance_min or daily), daily


def thresholds_from(settings: dict) -> tuple[int, int]:
    selection = settings["selection"]
    return selection["relevance_min_for_discover"], selection["importance_min_for_daily"]


def apply_thresholds(connection: sqlite3.Connection, relevance_min: int, importance_min: int) -> int:
    """Recalcule ``relevant`` et ``daily`` des évaluations COURANTES. Retourne le nombre de lignes modifiées.

    L'historique (évaluations remplacées) n'est pas touché : il garde les décisions prises à l'époque.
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
