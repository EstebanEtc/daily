#!/usr/bin/env python3
"""Test RSS feeds WITHOUT touching the database.

For each feed: HTTP status, entry count, latest article, share of
entries with a description, sample title, warnings.

Usage (virtual environment active):
    python scripts/check_feeds.py                 # test all sources in config/sources.toml
    python scripts/check_feeds.py --url https://example.org/feed.xml   # test a feed of your choice
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.collector.fetch import fetch_feed, make_client  # noqa: E402
from app.collector.parse import FeedParseError, parse_feed  # noqa: E402
from app.core.config import load_settings, load_sources  # noqa: E402


def check(client, name: str, url: str, language: str | None, max_articles: int) -> bool:
    print(f"\n{name}" + (f"\n  {url}" if name != url else ""))
    result = fetch_feed(client, url, max_retries=1, backoff_seconds=1)
    if result.status != "ok":
        print(f"  ✗ failed: {result.error} ({result.duration_ms} ms)")
        return False
    try:
        parsed = parse_feed(result.content, language, max_articles)
    except FeedParseError as error:
        print(f"  ✗ HTTP {result.http_status} but unusable content: {error}")
        return False

    articles = parsed.articles
    if not articles:
        print(f"  ! HTTP {result.http_status}, valid feed but empty")
        return True
    dates = [article.published_at for article in articles if article.published_at]
    with_description = sum(1 for article in articles if article.description)
    average_length = (
        sum(len(article.description) for article in articles if article.description) // max(with_description, 1)
    )
    print(f"  ✓ HTTP {result.http_status} in {result.duration_ms} ms: {len(articles)} articles")
    print(f"    latest: {max(dates) if dates else 'no date provided'}"
          f" | undated: {len(articles) - len(dates)}")
    print(f"    descriptions: {with_description}/{len(articles)} (avg length {average_length} chars)")
    print(f"    images: {sum(1 for a in articles if a.image_url)}/{len(articles)}")
    print(f"    sample: {articles[0].title[:100]}")
    if parsed.warning:
        print(f"    ! {parsed.warning}")
    if parsed.skipped:
        print(f"    ! skipped entries: {parsed.skipped}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Test RSS feeds without writing to the database.")
    parser.add_argument("--url", help="test only this feed")
    arguments = parser.parse_args()

    settings = load_settings()
    max_articles = settings["collector"]["max_articles_per_feed"]

    if arguments.url:
        targets = [(arguments.url, arguments.url, None)]
    else:
        targets = [(s["name"], s["feed_url"], s.get("language")) for s in load_sources()["sources"]]

    with make_client(settings["collector"]) as client:
        results = [check(client, name, url, language, max_articles) for name, url, language in targets]
    print(f"\n{sum(results)}/{len(results)} usable feeds.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
