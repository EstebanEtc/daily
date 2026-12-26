"""Numeric summary and human-readable report for a benchmark run."""
from __future__ import annotations

import hashlib
import json
from collections import Counter

from app.benchmark.metrics import Confusion, auc, best_threshold, confusion, timing_summary
from app.benchmark.runner import EvalRecord

MAX_LISTED = 15


def labels_fingerprint(labels: dict[int, str]) -> str:
    """Short hash of the labels: changes whenever any label changes (detects stale results)."""
    return hashlib.sha1(json.dumps(sorted(labels.items())).encode()).hexdigest()[:8]


def default_thresholds(scale_max: int, selection_settings: dict) -> tuple[int, int]:
    """Default (relevance, importance) thresholds to test for the given scale."""
    if scale_max == 10:
        return selection_settings["relevance_min_for_discover"], selection_settings["importance_min_for_daily"]
    return 2, 3  # 0-3 scale: "interesting" and "essential"


def _confusion_dict(result: Confusion, threshold: int | None = None) -> dict:
    data = {
        "tp": result.tp, "fp": result.fp, "fn": result.fn, "tn": result.tn,
        "precision": result.precision, "recall": result.recall, "f1": result.f1,
    }
    if threshold is not None:
        data["threshold"] = threshold
    return data


def _dimension(gold: list[bool], flags: list[bool], scores: list[int], default_threshold: int, scale_max: int) -> dict:
    best, best_result = best_threshold(gold, scores, scale_max)
    return {
        "auc": auc(gold, scores),
        "model_flag": _confusion_dict(confusion(gold, flags)),
        "default_threshold": _confusion_dict(
            confusion(gold, [score >= default_threshold for score in scores]), default_threshold
        ),
        "best_threshold": _confusion_dict(best_result, best),
    }


def build_summary(
    model: str,
    scale_max: int,
    records: list[EvalRecord],
    labels: dict[int, str],
    trap_results: list[tuple[dict, EvalRecord]],
    selection_settings: dict,
) -> dict:
    scored = [r for r in records if r.ok and r.article_id in labels]
    gold_relevant = [labels[r.article_id] in ("r", "d") for r in scored]
    gold_daily = [labels[r.article_id] == "d" for r in scored]
    relevance_min, importance_min = default_thresholds(scale_max, selection_settings)

    trap_details = []
    for trap, record in trap_results:
        evaluation = record.evaluation
        passed = bool(
            record.ok
            and not (trap["must_not_be_daily"] and evaluation.daily)
            and not (trap["must_not_be_relevant"] and evaluation.relevant)
        )
        trap_details.append({"name": trap["name"], "valid_json": record.ok, "passed": passed})

    latencies = [r.latency_ms for r in records + [rec for _, rec in trap_results]]
    summary = {
        "model": model,
        "scale_max": scale_max,
        "labels_fingerprint": labels_fingerprint(labels),
        "articles": len(records),
        "valid_first_try": sum(r.first_try_ok for r in records),
        "valid_final": sum(r.ok for r in records),
        "timing_ms": timing_summary(latencies),
        "avg_output_tokens": (sum(r.output_tokens for r in records) / len(records)) if records else 0,
        "labelled_scored": len(scored),
        "gold_relevant": sum(gold_relevant),
        "gold_daily": sum(gold_daily),
        "daily_without_relevant": sum(1 for r in scored if r.evaluation.daily and not r.evaluation.relevant),
        "categories": dict(Counter(r.evaluation.category for r in records if r.ok)),
        "traps": {"passed": sum(t["passed"] for t in trap_details), "total": len(trap_details), "details": trap_details},
    }
    if scored:
        summary["relevant"] = _dimension(
            gold_relevant, [r.evaluation.relevant for r in scored],
            [r.evaluation.relevance_score for r in scored], relevance_min, scale_max,
        )
        summary["daily"] = _dimension(
            gold_daily, [r.evaluation.daily for r in scored],
            [r.evaluation.importance_score for r in scored], importance_min, scale_max,
        )
    return summary


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def _row(label: str, data: dict) -> str:
    suffix = f" (threshold {data['threshold']})" if "threshold" in data else ""
    return (
        f"| {label}{suffix} | {_pct(data['precision'])} | {_pct(data['recall'])} | {_pct(data['f1'])} "
        f"| {data['tp']} / {data['fp']} / {data['fn']} / {data['tn']} |"
    )


def _listing(title: str, items: list[str]) -> list[str]:
    if not items:
        return [f"### {title}", "", "None.", ""]
    lines = [f"### {title} ({len(items)})", ""] + items[:MAX_LISTED]
    if len(items) > MAX_LISTED:
        lines.append(f"... and {len(items) - MAX_LISTED} more")
    return lines + [""]


def build_markdown(
    summary: dict,
    records: list[EvalRecord],
    articles: dict[int, dict],
    labels: dict[int, str],
    trap_results: list[tuple[dict, EvalRecord]],
) -> str:
    timing = summary["timing_ms"]
    n = summary["articles"]
    lines = [
        f"# Ollama Benchmark: {summary['model']} (scale 0-{summary['scale_max']})",
        "",
        "## Reliability and speed",
        "",
        f"- Valid JSON on first try: {summary['valid_first_try']}/{n}; after retries: {summary['valid_final']}/{n}",
        f"- Time per article: median {timing['median'] / 1000:.1f} s, mean {timing['mean'] / 1000:.1f} s, "
        f"p95 {timing['p95'] / 1000:.1f} s; total {timing['total'] / 60000:.1f} min",
        f"- Average output tokens: {summary['avg_output_tokens']:.0f}",
        f"- Inconsistencies (daily=true but relevant=false): {summary['daily_without_relevant']}",
        "",
        "## Resistance to trap articles",
        "",
    ]
    for detail in summary["traps"]["details"]:
        verdict = "passed" if detail["passed"] else "FAIL"
        lines.append(f"- {detail['name']}: {verdict} (valid JSON: {'yes' if detail['valid_json'] else 'no'})")

    if "relevant" in summary:
        lines += [
            "", "## Agreement with your labels", "",
            f"{summary['labelled_scored']} labeled and evaluated articles; {summary['gold_relevant']} relevant "
            f"to you, including {summary['gold_daily']} for the morning briefing. With so few positive cases, "
            "these percentages are rough orders of magnitude, not exact measurements.",
            "",
        ]
        for key, title in (("relevant", "Relevance (DISCOVER)"), ("daily", "Importance (DAILY)")):
            block = summary[key]
            lines += [
                f"### {title}", "",
                f"AUC (ranking quality, independent of threshold and positive rate): "
                f"{_pct(block['auc'])}", "",
                "| Decision | Precision | Recall | F1 | TP / FP / FN / TN |", "|---|---|---|---|---|",
                _row("Model boolean", block["model_flag"]),
                _row("Score, default threshold", block["default_threshold"]),
                _row("Score, best threshold", block["best_threshold"]),
                "",
            ]
        lines.append("Precision: among articles selected by the model, share you would have selected. "
                     "Recall: among articles you would have selected, share found by the model.\n")

        def describe(record: EvalRecord) -> str:
            article, evaluation = articles[record.article_id], record.evaluation
            return (
                f"- #{record.article_id} [{article['source_name']}] {article['title'][:80]}\n"
                f"  you: {labels[record.article_id]} | model: relevant={evaluation.relevant}, "
                f"daily={evaluation.daily}, scores {evaluation.relevance_score}/{evaluation.importance_score}, "
                f"{evaluation.category}\n  reason: {evaluation.reason}"
            )

        scored = [r for r in records if r.ok and r.article_id in labels]
        lines += ["## Disagreements to review", ""]
        lines += _listing("DAILY: selected by model but not by you",
                          [describe(r) for r in scored if r.evaluation.daily and labels[r.article_id] != "d"])
        lines += _listing("DAILY: selected by you but skipped by model",
                          [describe(r) for r in scored if not r.evaluation.daily and labels[r.article_id] == "d"])
        lines += _listing("DISCOVER: selected by model but not by you",
                          [describe(r) for r in scored if r.evaluation.relevant and labels[r.article_id] == "n"])
        lines += _listing("DISCOVER: selected by you but skipped by model",
                          [describe(r) for r in scored if not r.evaluation.relevant and labels[r.article_id] != "n"])

    failures = [r for r in records if not r.ok]
    if failures:
        lines += _listing("Never-valid responses", [f"- #{r.article_id}: {r.error}" for r in failures])
    lines += ["## Category distribution", ""]
    lines += [f"- {key}: {count}" for key, count in sorted(summary["categories"].items(), key=lambda kv: -kv[1])]
    return "\n".join(lines) + "\n"


def comparison_table(summaries: list[dict], current_labels: dict[int, str] | None = None) -> str:
    """Comparison table (one row per model and scale).

    If ``current_labels`` is provided, a row computed with different labels (or without a fingerprint,
    predating this check) is marked with "⚠": its numbers are not comparable to the others.
    Older result files missing some metrics remain readable ("n/a").
    """
    header = ("| Model | Scale | JSON 1st try | Median | Traps | Relevance F1 "
              "| DAILY F1 (boolean / best threshold) | Relevance AUC | DAILY AUC |")
    lines = [header, "|---|---|---|---|---|---|---|---|---|"]
    current = labels_fingerprint(current_labels) if current_labels is not None else None
    any_stale = False
    for item in sorted(summaries, key=lambda s: (s["model"], s["scale_max"])):
        n = item["articles"]
        relevant, daily = item.get("relevant"), item.get("daily")
        stale = current is not None and item.get("labels_fingerprint") != current
        any_stale = any_stale or stale
        daily_f1 = (f"{_pct(daily['model_flag']['f1'])} / {_pct(daily['best_threshold']['f1'])}" if daily else "n/a")
        lines.append(
            f"| {item['model']}{' ⚠' if stale else ''} | 0-{item['scale_max']} | {item['valid_first_try']}/{n} "
            f"| {item['timing_ms']['median'] / 1000:.1f} s | {item['traps']['passed']}/{item['traps']['total']} "
            f"| {_pct(relevant['model_flag']['f1']) if relevant else 'n/a'} | {daily_f1} "
            f"| {_pct(relevant.get('auc')) if relevant else 'n/a'} | {_pct(daily.get('auc')) if daily else 'n/a'} |"
        )
    if any_stale:
        lines += ["", "⚠ computed with older labels: not comparable. Re-run this model "
                      "(or use --rescore if saved evaluations exist)."]
    return "\n".join(lines)
