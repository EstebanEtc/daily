"""Analyse d'un flux RSS/Atom (octets bruts) en articles normalisés."""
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
    """Le contenu reçu n'est pas un flux exploitable (page HTML, XML cassé, format inconnu)."""


@dataclass
class ParsedFeed:
    articles: list[NormalizedArticle]
    skipped: dict[str, int] = field(default_factory=dict)  # raison -> nombre d'entrées ignorées
    warning: str | None = None
    title: str | None = None       # titre du flux
    language: str | None = None    # langue déclarée par le flux ("en", "fr"...)


def _is_http(url: object) -> bool:
    return isinstance(url, str) and url.lower().startswith(("http://", "https://"))


def _image_url(entry: feedparser.FeedParserDict) -> str | None:
    """Cherche une image fournie par le flux (media:thumbnail, media:content, enclosure)."""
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
    """Transforme le contenu d'un flux en articles normalisés.

    - Une entrée sans lien http(s) valide ou sans titre est ignorée (comptée dans ``skipped``).
    - Un flux légèrement mal formé mais lisible est accepté, avec un avertissement.
    - Un contenu illisible (par ex. une page HTML de blocage) lève ``FeedParseError``.
    """
    parsed = feedparser.parse(content)
    entries = list(parsed.entries)

    feed_title = clean_text(parsed.feed.get("title")) or None
    declared = str(parsed.feed.get("language") or "")[:2].lower()
    feed_language = declared if declared.isalpha() and len(declared) == 2 else None

    benign_bozo = isinstance(parsed.get("bozo_exception"), feedparser.CharacterEncodingOverride)
    if not entries:
        if parsed.get("bozo") and not benign_bozo:
            raise FeedParseError(f"flux illisible ({type(parsed.get('bozo_exception')).__name__})")
        if not parsed.get("version"):  # contenu vide ou sans aucune structure de flux (la clé peut même être absente)
            raise FeedParseError("format de flux non reconnu ou contenu vide")
        return ParsedFeed(articles=[], title=feed_title, language=feed_language)  # flux valide mais vide

    warning = None
    if parsed.get("bozo") and not benign_bozo:
        warning = f"flux mal formé mais lisible ({type(parsed.get('bozo_exception')).__name__})"

    articles: list[NormalizedArticle] = []
    skipped: dict[str, int] = {}

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    for entry in entries[:max_articles]:
        link = entry.get("link") or (entry.get("id") if _is_http(entry.get("id")) else None)
        if not link:
            skip("sans lien")
            continue
        try:
            canonical = canonicalize_url(link)
        except ValueError:
            skip("lien invalide")
            continue
        title = clean_text(entry.get("title"))
        if not title:
            skip("sans titre")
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
