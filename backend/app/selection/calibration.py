"""Calibration des seuils de décision d'après le flux RÉEL et vos étiquettes.

Deux sources d'information complémentaires :
  * le flux réel (tous les articles évalués) fixe le VOLUME : combien d'articles par jour passent chaque seuil ;
  * vos étiquettes vérifient la QUALITÉ : à partir de quel seuil les articles retenus sont ceux que vous retiendriez.
Rien n'est appliqué automatiquement : le script propose, vous décidez (config/settings.local.toml).
"""
from __future__ import annotations

from dataclasses import dataclass

from app.benchmark.metrics import confusion


@dataclass(frozen=True)
class ThresholdRow:
    threshold: int
    selected: int                   # articles qui atteignent le seuil
    precision: float | None
    recall: float | None
    f1: float | None


def score_distribution(scores: list[int], scale_max: int = 10) -> list[int]:
    """Nombre d'articles pour chaque score de 0 à ``scale_max``."""
    counts = [0] * (scale_max + 1)
    for score in scores:
        counts[max(0, min(scale_max, score))] += 1
    return counts


def threshold_table(gold: list[bool], scores: list[int], scale_max: int = 10) -> list[ThresholdRow]:
    """Précision, rappel et F1 de la règle « score ≥ seuil » pour chaque seuil de 1 à ``scale_max``."""
    rows = []
    for threshold in range(1, scale_max + 1):
        result = confusion(gold, [score >= threshold for score in scores])
        rows.append(ThresholdRow(threshold, result.tp + result.fp, result.precision, result.recall, result.f1))
    return rows


def recommend_threshold(gold: list[bool], scores: list[int], scale_max: int = 10, tolerance: float = 0.02) -> int | None:
    """Seuil recommandé d'après vos étiquettes : le MILIEU du plateau des meilleurs F1.

    Plusieurs seuils voisins donnent souvent un F1 équivalent (à ``tolerance`` près) : prendre le milieu de ce plateau est plus
    robuste que son bord, car l'échantillon est petit. None s'il manque des cas positifs ou négatifs.
    """
    if not any(gold) or all(gold):
        return None
    rows = [row for row in threshold_table(gold, scores, scale_max) if row.f1 is not None]
    if not rows:
        return None
    best = max(row.f1 for row in rows)
    plateau = [row.threshold for row in rows if row.f1 >= best - tolerance]
    return plateau[len(plateau) // 2]


recommend_relevance_threshold = recommend_threshold   # nom historique


def daily_volume(scores_by_day: dict[str, list[int]], threshold: int) -> float:
    """Nombre MOYEN d'articles par jour atteignant le seuil (sur les jours où des articles ont été évalués)."""
    if not scores_by_day:
        return 0.0
    return sum(sum(1 for score in scores if score >= threshold) for scores in scores_by_day.values()) / len(scores_by_day)


def volume_ceiling_threshold(scores_by_day: dict[str, list[int]], ceiling_per_day: float, scale_max: int = 10) -> int:
    """Plus petit seuil d'importance pour lequel le volume moyen ne dépasse pas ``ceiling_per_day`` articles par jour.

    Le volume est un PLAFOND, jamais un objectif : si le flux est modeste, ce seuil peut être très bas sans que cela
    justifie de l'adopter (aucun minimum d'articles n'est imposé). Voir ``recommend_importance_threshold``.
    """
    for threshold in range(1, scale_max + 1):
        if daily_volume(scores_by_day, threshold) <= ceiling_per_day:
            return threshold
    return scale_max


recommend_importance_threshold = volume_ceiling_threshold   # nom historique


def propose_importance_threshold(volume_threshold: int, quality_threshold: int | None, current: int) -> int:
    """Seuil d'importance proposé : le plus exigeant entre le plafond de volume et le seuil de qualité.

    Le seuil de qualité vient de vos étiquettes ; à défaut, on ne descend pas sous le seuil actuel (aucune raison de
    laisser entrer plus d'articles dans DAILY sans l'avoir vérifié). On ne l'abaisse donc jamais pour « atteindre » un volume.
    """
    return max(volume_threshold, quality_threshold if quality_threshold is not None else current)
