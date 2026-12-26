#!/usr/bin/env python3
"""Evaluate recent articles that need scoring using the model (Ollama): this powers DISCOVER.

INCREMENTAL: only recent articles that are topic representatives, pass the prefilter, and lack an
up-to-date evaluation (new, updated by the source, or modified model / prompt / profile) are evaluated.
Rerunning the command does no redundant work. Ctrl+C finishes the current article and stops cleanly (resumable).

Prerequisite: the Ollama app is running (menu bar icon) and the model is installed.

Usage (virtual environment active):
    python scripts/evaluate.py                 # evaluate pending articles (cap: [ai] max_articles_per_run)
    python scripts/evaluate.py --dry-run       # show what would be evaluated without calling the model
    python scripts/evaluate.py --limit 20      # evaluate only the 20 most recent articles
"""
import argparse
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ai.provider import OllamaProvider  # noqa: E402
from app.core.config import load_categories, load_settings, resolve_path  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.migrate import migrate  # noqa: E402
from app.db.seed import sync_categories  # noqa: E402
from app.pipeline.collect import create_run  # noqa: E402
from app.pipeline.lock import PipelineFileLock  # noqa: E402
from app.pipeline.runs import finish_run  # noqa: E402
from app.selection.evaluate import build_context, run_evaluation, scan_articles  # noqa: E402
from app.selection.thresholds import apply_thresholds, flags_for, thresholds_from  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate recent articles with the model.")
    parser.add_argument("--limit", type=int, help="maximum number of articles to evaluate")
    parser.add_argument("--dry-run", action="store_true", help="list what would be evaluated without calling the model")
    arguments = parser.parse_args()

    if arguments.limit is not None and arguments.limit <= 0:
        parser.error("--limit must be a positive integer")

    settings = load_settings()
    db_path = resolve_path(settings["paths"]["database"])
    lock = PipelineFileLock(db_path)
    if not lock.acquire():
        print("Another pipeline run is already in progress. Try again once it finishes.")
        return 1

    connection = None
    provider = None
    try:
        connection = connect(db_path)
        migrate(connection)
        sync_categories(connection, load_categories())
        relevance_min, importance_min = thresholds_from(settings)
        apply_thresholds(connection, relevance_min, importance_min)

        provider = OllamaProvider(settings["ollama"])
        if not arguments.dry_run:
            status = provider.status()
            if not status.ready:
                print(f"✗ {status.error}")
                if not status.reachable:
                    print("  Start Ollama, then rerun this command.")
                return 1

        context = build_context(connection, settings, provider.model)
        scan = scan_articles(connection, context, settings)
        reasons = {}
        for candidate in scan.candidates:
            reasons[candidate.reason] = reasons.get(candidate.reason, 0) + 1
        detail = ", ".join(f"{count} {reason}" for reason, count in reasons.items()) or "none"
        print(f"Model {context.model} · profile v{context.profile_version} · {settings['prefilter']['freshness_days']}-day window")
        print(f"To evaluate: {len(scan.candidates)} ({detail}) · up to date: {scan.up_to_date} · "
              f"given up after failures: {scan.given_up} · rejected by prefilter: {scan.rejected}")

        cap = min(arguments.limit or 10**9, settings["ai"]["max_articles_per_run"])
        if arguments.dry_run:
            for candidate in scan.candidates[:15]:
                print(f"  - [{candidate.reason}] {candidate.article['title'][:90]}")
            if len(scan.candidates) > 15:
                print(f"  ... and {len(scan.candidates) - 15} more")
            print(f"(a real run would process {min(len(scan.candidates), cap)})")
            return 0
        if not scan.candidates:
            print("Nothing to evaluate.")
            return 0

        cancel = {"requested": False}

        def on_interrupt(signum, frame):
            if cancel["requested"]:
                raise KeyboardInterrupt
            cancel["requested"] = True
            print("\n  Stop requested: finishing current article, then stopping evaluation (press Ctrl+C again to force).", flush=True)

        previous_handler = signal.signal(signal.SIGINT, on_interrupt)

        def on_progress(position, total, candidate, record):
            title = candidate.article["title"][:60]
            if record.ok:
                evaluation = record.evaluation
                relevant, daily = flags_for(evaluation.relevance_score, evaluation.importance_score, relevance_min, importance_min)
                mark = "DAILY" if daily else ("DISCOVER" if relevant else "·")
                print(f"[{position:>3}/{total}] {record.latency_ms / 1000:4.1f} s  relevance {evaluation.relevance_score:>2}  "
                      f"importance {evaluation.importance_score:>2}  {mark:<8} {title}", flush=True)
            else:
                print(f"[{position:>3}/{total}] {record.latency_ms / 1000:4.1f} s  ✗ failed: {record.error}  {title}", flush=True)

        run_id = create_run(connection, "manual", [])
        try:
            outcome = run_evaluation(
                connection, provider, context, settings, run_id=run_id,
                should_cancel=lambda: cancel["requested"],
                limit=arguments.limit, on_progress=on_progress,
            )
        except BaseException as error:
            row = connection.execute("SELECT status FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
            if row and row["status"] == "running":
                finish_run(connection, run_id, "failed", error=f"interrupted: {type(error).__name__}: {error}")
            raise
        finally:
            signal.signal(signal.SIGINT, previous_handler)

        if outcome.cancelled:
            finish_run(connection, run_id, "cancelled", note=f"{outcome.evaluated}/{outcome.to_evaluate} evaluated before stop")
        elif outcome.aborted:
            finish_run(connection, run_id, "failed", error=outcome.aborted)
        else:
            finish_run(connection, run_id, "succeeded")

        average = outcome.duration_s / outcome.evaluated if outcome.evaluated else 0
        print(f"\n{outcome.succeeded} evaluated, {outcome.failed} failed; {outcome.relevant} relevant (threshold {relevance_min}), "
              f"{outcome.daily} important (threshold {importance_min}); {outcome.duration_s / 60:.1f} min, {average:.1f} s per article.")
        if outcome.deferred:
            print(f"{outcome.deferred} article(s) still to evaluate (cap reached): rerun the command to continue.")
        if outcome.cancelled:
            print("Evaluation interrupted: rerun the command to resume.")
        if outcome.aborted:
            print(f"✗ Stopped: {outcome.aborted}. Check that Ollama is running, then rerun: it resumes automatically.")
            return 1
        return 0
    finally:
        if provider is not None:
            provider.close()
        if connection is not None:
            connection.close()
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
