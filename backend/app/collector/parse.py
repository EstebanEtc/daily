"""Parse an RSS/Atom feed (raw bytes) into normalized articles."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import feedparser

from app.collector.normalize import (
    NormalizedArticle,
    canonicalize_url,
    clean_text,
    title_key,
    to_utc_iso,
    url_hash,
)

_IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif")


class FeedParseError(Exception):
    """The received payload is not a usable feed (HTML page, broken XML, unknown format)."""


@dataclass
class ParsedFeed:
    articles: list[NormalizedArticle]
    skipped: dict[str, int] = field(default_factory=dict)  # reason -> count of skipped entries
    warning: str | None = None
    title: str | None = None       # feed title
    language: str | None = None    # language declared by the feed ("en", "fr"...)


def _is_http(url: object) -> bool:
    return isinstance(url, str) and url.lower().startswith(("http://", "https://"))


def _image_url(entry: feedparser.FeedParserDict) -> str | None:
    """Look for an image provided by the feed (media:thumbnail, media:content, enclosure)."""
    for item in entry.get("media_thumbnail") or []:
        if _is_http(item.get("url")):
            return item["url"]
    for item in entry.get("media_content") or []:
        url = item.get("url")
        kind = f"{item.get('medium', '')} {item.get('type', '')}"
        if _is_http(url) and ("image" in kind or url.lower().split("?")[0].endswith(_IMAGE_EXTENSIONS)):
            return url
    for item in entry.get("enclosures") or []:
        if _is_http(item.get("href")) and str(item.get("type", "")).startswith("image"):
            return item["href"]
    return None


def parse_feed(
    content: bytes,
    language: str | None = None,
    max_articles: int = 100,
    now: datetime | None = None,
) -> ParsedFeed:
    """Parse feed bytes into normalized articles.

    - Entries without a valid http(s) link or title are skipped (counted in ``skipped``).
    - Slightly malformed but readable feeds are accepted with a warning.
    - Unreadable payloads (e.g., an HTML block page) raise ``FeedParseError``.
    """
    parsed = feedparser.parse(content)
    entries = list(parsed.entries)

    feed_title = clean_text(parsed.feed.get("title")) or None
    declared = str(parsed.feed.get("language") or "")[:2].lower()
    feed_language = declared if declared.isalpha() and len(declared) == 2 else None

    benign_bozo = isinstance(parsed.get("bozo_exception"), feedparser.CharacterEncodingOverride)
    if not entries:
        if parsed.get("bozo") and not benign_bozo:
            raise FeedParseError(f"unreadable feed ({type(parsed.get('bozo_exception')).__name__})")
        if not parsed.get("version"):  # empty payload or no feed structure (key may even be missing)
            raise FeedParseError("unrecognized feed format or empty content")
        return ParsedFeed(articles=[], title=feed_title, language=feed_language)  # valid but empty feed

    warning = None
    if parsed.get("bozo") and not benign_bozo:
        warning = f"malformed but readable feed ({type(parsed.get('bozo_exception')).__name__})"

    articles: list[NormalizedArticle] = []
    skipped: dict[str, int] = {}

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    for entry in entries[:max_articles]:
        link = entry.get("link") or (entry.get("id") if _is_http(entry.get("id")) else None)
        if not link:
            skip("missing link")
            continue
        try:
            canonical = canonicalize_url(link)
        except ValueError:
            skip("invalid link")
            continue
        title = clean_text(entry.get("title"))
        if not title:
            skip("missing title")
            continue
        description = clean_text(entry.get("summary")) or None
        published = to_utc_iso(entry.get("published_parsed") or entry.get("updated_parsed"), now)

        articles.append(
            NormalizedArticle(
                url_hash=url_hash(canonical),
                canonical_url=canonical,
                title=title,
                title_key=title_key(title),
                description=description,
                author=clean_text(entry.get("author")) or None,
                language=language,
                published_at=published,
                image_url=_image_url(entry),
                guid=entry.get("id"),
            )
        )
    return ParsedFeed(articles=articles, skipped=skipped, warning=warning, title=feed_title, language=feed_language)
