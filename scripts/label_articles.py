#!/usr/bin/env python3
"""Label a sample of articles: this is your reference set for comparing models.

For each article, enter one letter then Return:
  n  not for me (off-topic, noise)
  r  relevant: interesting, but not important enough for the morning briefing (-> DISCOVER)
  d  important: must read in the morning briefing (-> DAILY)
  s  skip            u  go back to the previous article            q  quit (your answers are saved)

Answer based on the title and description only (that is all the model sees).
Be selective with "d": most articles should not be marked "d".
You can stop and resume at any time.

Batches: batch 1 (60 articles, 14 days) is your initial reference set. Batch 2 (--batch 2: 40 recent,
previously unseen articles) is used to VERIFY DISCOVER/DAILY thresholds: label it BEFORE looking at the AI's
choices, using the strict criterion ("d" = belongs in an ordinary day's briefing with room for only about ten articles total).

Usage (virtual environment active):
    python scripts/label_articles.py                 # batch 1: 60 articles from the last 14 days
    python scripts/label_articles.py --batch 2       # batch 2: 40 recent articles, disjoint from batch 1
    python scripts/label_articles.py --count 80 --days 10 --new-sample   # draw a new sample for the batch (overwrites old one)
    python scripts/label_articles.py --review d      # review only articles labelled "d"
"""
import argparse
import shutil
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.benchmark.sample import (  # noqa: E402
    batch_files, fetch_articles, load_all_samples, load_labels, load_sample, remove_label, review_queue, save_label,
    save_sample, select_sample,
)
from app.core.config import PROJECT_ROOT, load_settings, resolve_path  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.migrate import migrate  # noqa: E402

BENCH_DIR = PROJECT_ROOT / "data" / "benchmark"


def show(position: int, total: int, article: dict, current: str | None) -> None:
    width = max(40, min(shutil.get_terminal_size().columns, 100) - 2)
    print("\n" + "─" * width)
    print(f"[{position}/{total}] {article['source_name']} · {(article['published_at'] or '?')[:10]}"
          + (f"   (already labelled: {current})" if current else ""))
    print(textwrap.fill(article["title"], width))
    print()
    print(textwrap.fill(article["description"] or "(no description)", width))


def review(sample: list[int], articles: dict, letter: str, labels_file: Path) -> None:
    """Review articles labelled ``letter``: keep them or change their label."""
    if not labels_file.exists():
        print("No labels to review.")
        return
    backup = labels_file.with_name(labels_file.stem + "_before_review.json")
    if not backup.exists():  # one-time backup before the very first review
        shutil.copy(labels_file, backup)
        print(f"Original labels backed up to {backup.name}.")
    queue = review_queue(sample, load_labels(labels_file), letter)
    print(f"{len(queue)} article(s) labelled \"{letter}\" to review.")
    if letter == "d":
        print("Criterion: keep \"d\" only if you would put it in an ORDINARY day's briefing,\n"
              "where there is room for only about ten articles total (across all topics).\n"
              "Otherwise: \"r\" (relevant, for DISCOVER) or \"n\".\n"
              "Return or \"k\" = keep as is; n / r / d = change; q = quit.")
    for position, article_id in enumerate(queue, start=1):
        if article_id not in articles:
            continue
        show(position, len(queue), articles[article_id], letter)
        try:
            answer = input("\n[k/n/r/d/q] > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if answer == "q":
            return
        if answer in ("n", "r", "d") and answer != letter:
            save_label(labels_file, article_id, answer)
    labels = load_labels(labels_file)
    counts = {key: sum(1 for v in labels.values() if v == key) for key in "nrd"}
    print(f"\nLabels after review: {counts['n']} no, {counts['r']} relevant, {counts['d']} important.")
    print("Recompute results without rerunning models:  python scripts/benchmark_ollama.py --rescore")


def main() -> int:
    parser = argparse.ArgumentParser(description="Label a sample of articles.")
    parser.add_argument("--batch", type=int, default=1, help="label batch number (1 = initial set, 2 = verification)")
    parser.add_argument("--count", type=int, help="sample size (default: 60 for batch 1, 40 afterwards)")
    parser.add_argument("--days", type=int, help="maximum article age (default: 14 days for batch 1, 7 afterwards)")
    parser.add_argument("--new-sample", action="store_true", help="draw a new sample (overwrites the old one)")
    parser.add_argument("--review", choices=("n", "r", "d"), help="review articles with this label")
    arguments = parser.parse_args()

    if arguments.batch < 1:
        parser.error("--batch starts at 1")
    first = arguments.batch == 1
    count, days = arguments.count or (60 if first else 40), arguments.days or (14 if first else 7)
    sample_file, labels_file = batch_files(BENCH_DIR, arguments.batch)

    connection = connect(resolve_path(load_settings()["paths"]["database"]))
    try:
        migrate(connection)
        sample = None if arguments.new_sample else load_sample(sample_file)
        if arguments.review:
            if not sample or not labels_file.exists():
                print(f"No sample or labels found for batch {arguments.batch} yet. "
                      "Run this command without --review first to label articles.")
                return 0
            articles = {article["id"]: article for article in fetch_articles(connection, sample)}
            review(sample, articles, arguments.review, labels_file)
            return 0
        if sample is None:
            # A new batch NEVER reuses an article already drawn in another batch.
            exclude = load_all_samples(BENCH_DIR) - set(load_sample(sample_file) or [])
            sample = select_sample(connection, count, days, exclude=exclude)
            if len(sample) < (20 if first else 10):
                print(f"Only {len(sample)} eligible article(s): run scripts/collect.py first (and wait for new articles).")
                return 1
            save_sample(sample_file, sample)
            print(f"New sample of {len(sample)} articles saved (batch {arguments.batch}).")
        if arguments.new_sample and labels_file.exists():
            labels_file.unlink()  # old labels no longer match the new sample

        articles = {article["id"]: article for article in fetch_articles(connection, sample)}
        labels = load_labels(labels_file)
        print(__doc__.split("Batches:")[0])
        if not first:
            print(f"BATCH {arguments.batch}: answer based on title and description only, without looking at the AI's choices. Strict criterion for \"d\":\n"
                  "belongs in an ORDINARY day's briefing with room for only about ten articles total.\n")
        print(f"{len(labels)}/{len(sample)} already labelled.")

        index = 0
        while index < len(sample):
            article_id = sample[index]
            article = articles.get(article_id)
            if article is None or (article_id in labels):
                index += 1
                continue
            show(index + 1, len(sample), article, None)
            try:
                answer = input("\n[n/r/d/s/u/q] > ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if answer == "q":
                break
            if answer == "s":
                index += 1
            elif answer == "u":
                previous = [i for i in range(index) if sample[i] in labels]
                if previous:
                    index = previous[-1]
                    remove_label(labels_file, sample[index])
                    labels = load_labels(labels_file)
            elif answer in ("n", "r", "d"):
                save_label(labels_file, article_id, answer)
                labels = load_labels(labels_file)
                index += 1
            else:
                print("Unrecognized answer: n, r, d, s, u, or q.")

        counts = {key: sum(1 for v in labels.values() if v == key) for key in "nrd"}
        print(f"\n{len(labels)}/{len(sample)} labelled: {counts['n']} no, {counts['r']} relevant, {counts['d']} important.")
        print("You can resume anytime with the same command.")
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
