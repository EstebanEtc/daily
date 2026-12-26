"""Simple metrics: confusion matrix, threshold sweep, timing statistics."""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Confusion:
    tp: int
    fp: int
    fn: int
    tn: int

    @property
    def precision(self) -> float | None:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float | None:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None

    @property
    def f1(self) -> float | None:
        precision, recall = self.precision, self.recall
        if precision is None or recall is None or precision + recall == 0:
            return None
        return 2 * precision * recall / (precision + recall)


def confusion(gold: list[bool], predicted: list[bool]) -> Confusion:
    if len(gold) != len(predicted):
        raise ValueError("lists have different lengths")
    pairs = list(zip(gold, predicted))
    return Confusion(
        tp=sum(1 for g, p in pairs if g and p),
        fp=sum(1 for g, p in pairs if not g and p),
        fn=sum(1 for g, p in pairs if g and not p),
        tn=sum(1 for g, p in pairs if not g and not p),
    )


def auc(gold: list[bool], scores: list[int]) -> float | None:
    """Probability that a "positive" article receives a higher score than a "negative" article.

    50% = random, 100% = perfect ranking. Ties count as half a win. Unlike F1, this metric depends
    neither on the threshold nor on the positive rate: it measures only the model's ability to RANK.
    Returns None if positives or negatives are missing.
    """
    if len(gold) != len(scores):
        raise ValueError("lists have different lengths")
    positives = [score for score, label in zip(scores, gold) if label]
    negatives = [score for score, label in zip(scores, gold) if not label]
    if not positives or not negatives:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in positives for n in negatives)
    return wins / (len(positives) * len(negatives))


def best_threshold(gold: list[bool], scores: list[int], max_score: int) -> tuple[int, Confusion]:
    """Threshold (score >= threshold) that maximizes F1; ties break to the stricter one. Used for CALIBRATION, not scoring."""
    best: tuple[float, int, Confusion] | None = None
    for threshold in range(1, max_score + 1):
        result = confusion(gold, [score >= threshold for score in scores])
        candidate = (result.f1 if result.f1 is not None else -1.0, threshold, result)
        if best is None or candidate[:2] >= best[:2]:
            best = candidate
    assert best is not None
    return best[1], best[2]


def percentile(values: list[float], fraction: float) -> float:
    """Nearest rank (e.g. fraction=0.95 for the 95th percentile)."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def timing_summary(latencies_ms: list[float]) -> dict[str, float]:
    if not latencies_ms:
        return {"mean": 0.0, "median": 0.0, "p95": 0.0, "total": 0.0}
    return {
        "mean": sum(latencies_ms) / len(latencies_ms),
        "median": percentile(latencies_ms, 0.5),
        "p95": percentile(latencies_ms, 0.95),
        "total": sum(latencies_ms),
    }
