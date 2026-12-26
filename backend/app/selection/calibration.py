"""Threshold calibration based on the REAL feed and your labels.

Two complementary sources of information:
  * the real feed (all evaluated articles) determines VOLUME: how many articles per day pass each threshold;
  * your labels verify QUALITY: from which threshold onward selected articles match the ones you would pick.
Nothing is applied automatically: this module proposes, you decide (config/settings.local.toml).
"""
from __future__ import annotations

from dataclasses import dataclass

from app.benchmark.metrics import confusion


@dataclass(frozen=True)
class ThresholdRow:
    threshold: int
    selected: int                   # articles that reach the threshold
    precision: float | None
    recall: float | None
    f1: float | None


def score_distribution(scores: list[int], scale_max: int = 10) -> list[int]:
    """Number of articles for each score from 0 to ``scale_max``."""
    counts = [0] * (scale_max + 1)
    for score in scores:
        counts[max(0, min(scale_max, score))] += 1
    return counts


def threshold_table(gold: list[bool], scores: list[int], scale_max: int = 10) -> list[ThresholdRow]:
    """Precision, recall, and F1 of the rule "score >= threshold" for each threshold from 1 to ``scale_max``."""
    rows = []
    for threshold in range(1, scale_max + 1):
        result = confusion(gold, [score >= threshold for score in scores])
        rows.append(ThresholdRow(threshold, result.tp + result.fp, result.precision, result.recall, result.f1))
    return rows


def recommend_threshold(gold: list[bool], scores: list[int], scale_max: int = 10, tolerance: float = 0.02) -> int | None:
    """Recommended threshold from your labels: the MIDDLE of the plateau of best F1 scores.

    Several adjacent thresholds often yield similar F1 (within ``tolerance``): picking the middle of that
    plateau is more robust than an edge, since the sample is small. None if positives or negatives are missing.
    """
    if not any(gold) or all(gold):
        return None
    rows = [row for row in threshold_table(gold, scores, scale_max) if row.f1 is not None]
    if not rows:
        return None
    best = max(row.f1 for row in rows)
    plateau = [row.threshold for row in rows if row.f1 >= best - tolerance]
    return plateau[len(plateau) // 2]


recommend_relevance_threshold = recommend_threshold   # legacy name


def daily_volume(scores_by_day: dict[str, list[int]], threshold: int) -> float:
    """AVERAGE number of articles per day reaching the threshold (over days with evaluated articles)."""
    if not scores_by_day:
        return 0.0
    return sum(sum(1 for score in scores if score >= threshold) for scores in scores_by_day.values()) / len(scores_by_day)


def volume_ceiling_threshold(scores_by_day: dict[str, list[int]], ceiling_per_day: float, scale_max: int = 10) -> int:
    """Lowest importance threshold where average volume does not exceed ``ceiling_per_day`` articles per day.

    Volume is a CEILING, never a target: if feed traffic is modest, this threshold can be very low without
    justifying adopting it (no minimum article count is enforced). See ``recommend_importance_threshold``.
    """
    for threshold in range(1, scale_max + 1):
        if daily_volume(scores_by_day, threshold) <= ceiling_per_day:
            return threshold
    return scale_max


recommend_importance_threshold = volume_ceiling_threshold   # legacy name


def propose_importance_threshold(volume_threshold: int, quality_threshold: int | None, current: int) -> int:
    """Proposed importance threshold: the stricter of the volume ceiling and the quality threshold.

    The quality threshold comes from your labels; otherwise, do not drop below the current threshold
    (no reason to let more articles into DAILY without verifying it). Never lowered to "hit" a volume.
    """
    return max(volume_threshold, quality_threshold if quality_threshold is not None else current)
