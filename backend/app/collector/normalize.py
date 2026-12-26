"""Pure normalization functions (no network or database access).

Principle: displayed text (title, description) comes verbatim from the source; we only
strip HTML markup and excess whitespace. Normalized forms (URL key, title key) are used
solely for duplicate detection, never for display.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from time import struct_time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.timeutil import ISO_FORMAT

# Tracking query parameters that do not affect page content.
_TRACKING_PARAMS = frozenset(
    {
        "fbclid", "gclid", "dclid", "msclkid", "igshid", "mc_cid", "mc_eid", "xtor", "ocid",
        "at_medium", "at_campaign", "at_source", "at_custom1", "at_custom2", "at_custom3",
        "at_custom4", "ref_src", "cmp", "cmpid", "spm",
    }
)
_TRACKING_PREFIXES = ("utm_",)
_DEFAULT_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True)
class NormalizedArticle:
    """An article as handled by the pipeline, ready to be stored."""

    url_hash: str
    canonical_url: str
    title: str
    title_key: str
    description: str | None
    author: str | None
    language: str | None
    published_at: str | None  # UTC ISO-8601, or None if not provided by the source
    image_url: str | None
    guid: str | None


# ------------------------------------------------------------------ URL


def canonicalize_url(url: str) -> str:
    """Clean a URL: strip fragment and tracking params, lowercase host, sort query params.

    Scheme (http/https) and path are preserved because this URL is also used to open
    the original article. Raises ``ValueError`` if not a valid http(s) URL.
    """
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in _DEFAULT_PORTS or not host:
        raise ValueError(f"invalid http(s) URL: {url!r}")
    try:
        port = parts.port
    except ValueError as error:
        raise ValueError(f"invalid port in URL: {url!r}") from error

    netloc = f"[{host}]" if ":" in host else host  # IPv6
    if port and port != _DEFAULT_PORTS[scheme]:
        netloc = f"{netloc}:{port}"

    query_pairs = [
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if name.lower() not in _TRACKING_PARAMS and not name.lower().startswith(_TRACKING_PREFIXES)
    ]
    query = urlencode(sorted(query_pairs))
    return urlunsplit((scheme, netloc, parts.path or "/", query, ""))


def url_key(canonical_url: str) -> str:
    """Identity key for a URL: ignores scheme (http/https) and trailing slash."""
    parts = urlsplit(canonical_url)
    path = parts.path.rstrip("/")
    return f"{parts.netloc}{path}" + (f"?{parts.query}" if parts.query else "")


def url_hash(canonical_url: str) -> str:
    """Article identifier: SHA-256 of the URL key."""
    return hashlib.sha256(url_key(canonical_url).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ Text


class _TextExtractor(HTMLParser):
    """Extract plain text from an HTML fragment (ignores script/style, separates blocks)."""

    _BLOCK_TAGS = frozenset(
        {"p", "br", "div", "li", "ul", "ol", "tr", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"}
    )
    _SKIPPED_TAGS = frozenset({"script", "style"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self._SKIPPED_TAGS:
            self._skip_depth += 1
        elif tag in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIPPED_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def clean_text(value: str | None) -> str:
    """Strip HTML markup, decode entities, and collapse whitespace. Text stays intact."""
    if not value:
        return ""
    if "<" in value or "&" in value:
        extractor = _TextExtractor()
        extractor.feed(value)
        extractor.close()
        value = "".join(extractor.parts)
    return " ".join(value.split())


def title_key(title: str) -> str:
    """Normalize a title into a comparison key: no accents, case, or punctuation."""
    decomposed = unicodedata.normalize("NFKD", title)
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.sub(r"[\W_]+", " ", without_accents.casefold()).split())


def word_count(key: str) -> int:
    return len(key.split())


# ------------------------------------------------------------------ Dates


def to_utc_iso(parsed: struct_time | tuple | None, now: datetime | None = None) -> str | None:
    """Convert a feedparser timestamp (already UTC) to ISO-8601.

    Returns None if missing, invalid, or more than one day in the future (a bogus future
    date would distort "latest published" selection).
    """
    if not parsed:
        return None
    try:
        moment = datetime(*parsed[:6], tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    reference = now or datetime.now(timezone.utc)
    if moment > reference + timedelta(days=1):
        return None
    return moment.strftime(ISO_FORMAT)
