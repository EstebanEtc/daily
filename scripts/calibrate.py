#!/usr/bin/env python3
"""Helper for tuning decision thresholds (relevance for DISCOVER, importance for DAILY).

Two complementary views, based on already-evaluated articles (python scripts/evaluate.py):
  1. REAL FEED: how many articles per day pass each importance threshold (target DAILY volume);
  2. YOUR LABELS (python scripts/label_articles.py, batches 1 and 2): at which threshold the kept articles match those
     you would keep (precision, recall, AUC).

This command PROPOSES values; it modifies nothing. To apply them, copy them into config/settings.local.toml.

Usage (virtual environment active):
    python scripts/calibrate.py
    python scripts/calibrate.py --days 7 --target 12
    python scripts/calibrate.py --evaluate-labelled     # first evaluate labelled articles not yet scored (requires Ollama)
"""
import argparse
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ai.provider import OllamaProvider  # noqa: E402
from app.benchmark.metrics import auc  # noqa: E402
from app.benchmark.sample import load_all_labels  # noqa: E402
from app.core.config import PROJECT_ROOT, load_categories, load_settings, resolve_path  # noqa: E402
from app.core.timeutil import ISO_FORMAT  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.migrate import migrate  # noqa: E402
from app.db.seed import sync_categories  # noqa: E402
from app.selection.calibration import (  # noqa: E402
    daily_volume, propose_importance_threshold, recommend_threshold, score_distribution, threshold_table, volume_ceiling_threshold,
)
from app.selection.evaluate import build_context, evaluate_now, fetch_article  # noqa: E402
from app.selection.thresholds import thresholds_from  # noqa: E402

BENCH_DIR = PROJECT_ROOT / "data" / "benchmark"
CURRENT = "e.is_current = 1 AND e.status = 'ok'"


def pct(value):
    return "  n/a" if value is None else f"{value * 100:4.0f}%"


def bars(counts, width=30):
    peak = max(counts) or 1
    return [f"  {score:>2} | {'█' * round(width * count / peak):<{width}} {count}" for score, count in enumerate(counts)]


def evaluate_missing(connection, settings, labels):
    provider = OllamaProvider(settings["ollama"])
    try:
        status = provider.status()
        if not status.ready:
            print(f"✗ {status.error}  (--evaluate-labelled requires Ollama)")
            return False
        context = build_context(connection, settings, provider.model)
        missing = [
            article_id for article_id in labels
            if connection.execute(f"SELECT 1 FROM ai_evaluations e WHERE e.article_id = ? AND {CURRENT} AND e.model = ? AND e.prompt_version = ? AND e.profile_version = ?",
                                  (article_id, context.model, context.prompt_version, context.profile_version)).fetchone() is None
        ]
        print(f"{len(missing)} labelled article(s) to evaluate with the current configuration...")
        for position, article_id in enumerate(missing, start=1):
            article = fetch_article(connection, article_id)
            if article is None:
                continue
            record = evaluate_now(connection, provider, context, settings, article)
            print(f"  [{position}/{len(missing)}] {'ok' if record.ok else '✗ ' + str(record.error)}  {article['title'][:70]}", flush=True)
        return True
    finally:
        provider.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Threshold tuning helper.")
    parser.add_argument("--days", type=int, help="real-feed window, in days (default: [prefilter] freshness_days)")
    parser.add_argument("--target", type=float, help="DAILY article cap per day (default: [calibration] daily_target_per_day)")
    parser.add_argument("--evaluate-labelled", action="store_true", help="evaluate missing labelled articles first")
    arguments = parser.parse_args()

    if arguments.days is not None and arguments.days <= 0:
        parser.error("--days must be a positive integer")
    if arguments.target is not None and arguments.target <= 0:
        parser.error("--target must be positive")

    settings = load_settings()
    scale = settings["ai"]["scale_max"]
    relevance_min, importance_min = thresholds_from(settings)
    days = arguments.days if arguments.days is not None else settings["prefilter"]["freshness_days"]
    target = arguments.target if arguments.target is not None else settings["calibration"]["daily_target_per_day"]
    connection = connect(resolve_path(settings["paths"]["database"]))
    try:
        migrate(connection)
        sync_categories(connection, load_categories())
        labels = load_all_labels(BENCH_DIR)

        if arguments.evaluate_labelled:
            if not labels:
                print("No labels found: first run  python scripts/label_articles.py")
                return 1
            if not evaluate_missing(connection, settings, labels):
                return 1
            print()

        # ------------------------------------------------------------ real feed
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime(ISO_FORMAT)
        flow = connection.execute(
            f"""SELECT substr(COALESCE(a.published_at, a.first_seen_at), 1, 10) AS day, e.relevance_score, e.importance_score
                FROM articles a JOIN ai_evaluations e ON e.article_id = a.id AND {CURRENT}
                WHERE a.id IN (SELECT article_id FROM v_article_representative) AND COALESCE(a.published_at, a.first_seen_at) >= ?""",
            (since,),
        ).fetchall()
        if not flow:
            print(f"No articles evaluated over the last {days} days: first run  python scripts/evaluate.py")
            return 1
        by_day = defaultdict(list)
        for row in flow:
            by_day[row["day"]].append(row["importance_score"])

        print(f"REAL FEED: {len(flow)} evaluated articles over {len(by_day)} day(s) ({days}-day window)\n")
        print("Relevance score distribution:")
        print("\n".join(bars(score_distribution([r["relevance_score"] for r in flow], scale))))
        print("\nImportance score distribution:")
        print("\n".join(bars(score_distribution([r["importance_score"] for r in flow], scale))))

        volume_threshold = volume_ceiling_threshold(by_day, target, scale)
        print(f"\nDAILY volume by importance threshold (daily average; target cap: {target:g} per day, never a quota)")
        for threshold in range(1, scale + 1):
            volume = daily_volume(by_day, threshold)
            flag = "  <- current threshold" if threshold == importance_min else ""
            flag += "  <- lowest threshold under cap" if threshold == volume_threshold else ""
            print(f"  importance ≥ {threshold:>2} : {volume:5.1f} articles/day{flag}")

        # ------------------------------------------------------------ your labels
        labelled = []
        for article_id, label in labels.items():
            row = connection.execute(f"SELECT e.relevance_score, e.importance_score FROM ai_evaluations e WHERE e.article_id = ? AND {CURRENT}", (article_id,)).fetchone()
            if row is not None:
                labelled.append((label, row["relevance_score"], row["importance_score"]))
        print(f"\nYOUR LABELS: {len(labels)} total, {len(labelled)} with a current evaluation")
        relevance_recommendation = importance_quality = None
        if len(labelled) < 20:
            print("  Too few labelled AND evaluated articles to judge quality (minimum 20).")
            print("  Label a 2nd batch (python scripts/label_articles.py --batch 2) and/or run --evaluate-labelled.")
        else:
            for title, gold_of, scores, current in (
                ('RELEVANCE (DISCOVER): "relevant" = labels r or d', lambda label: label in ("r", "d"), [x[1] for x in labelled], relevance_min),
                ('IMPORTANCE (DAILY): "important" = label d', lambda label: label == "d", [x[2] for x in labelled], importance_min),
            ):
                gold = [gold_of(label) for label, _, _ in labelled]
                print(f"\n{title}\n  {sum(gold)} positives out of {len(gold)} · AUC (ranking quality): {pct(auc(gold, scores))}")
                best = recommend_threshold(gold, scores, scale)
                if title.startswith("RELEVANCE"):
                    relevance_recommendation = best
                else:
                    importance_quality = best
                print("  thresh  kept    precision  recall     F1")
                for row in threshold_table(gold, scores, scale):
                    flag = "  <- current" if row.threshold == current else ""
                    flag += "  <- midpoint of best F1 plateau" if row.threshold == best else ""
                    print(f"   ≥{row.threshold:>2}    {row.selected:>5}     {pct(row.precision)}   {pct(row.recall)}  {pct(row.f1)}{flag}")
            print("\n  With few positives, these percentages are rough orders of magnitude: look at trends, not single points.")

        # ------------------------------------------------------------ proposal
        print("\n" + "─" * 70)
        print("PROPOSAL (copy into config/settings.local.toml; nothing has been modified):\n")
        importance_proposal = propose_importance_threshold(volume_threshold, importance_quality, importance_min)
        print("[selection]")
        print(f"relevance_min_for_discover = {relevance_recommendation or relevance_min}"
              + ("   # midpoint of best F1 plateau on your labels" if relevance_recommendation else "   # unchanged: not enough labels"))
        reference = (f"quality on your labels ≥ {importance_quality}" if importance_quality is not None else f"current threshold {importance_min}, not enough labels")
        print(f"importance_min_for_daily = {importance_proposal}   # stricter of volume cap (≥ {volume_threshold}) and {reference}")
        print(f"                                                   → ≈ {daily_volume(by_day, importance_proposal):.1f} article(s)/day on evaluated feed; no minimum enforced")
        print("\nAfter updating, existing evaluations are recomputed on next startup without calling the model.")
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
