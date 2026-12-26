"""Feed autodiscovery: finds RSS/Atom feed URLs from an HTML page (<link rel="alternate">)."""
from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urljoin

_FEED_TYPES = ("application/rss+xml", "application/atom+xml")


class _LinkCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.feeds: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag != "link":
            return
        values = {name.lower(): (value or "") for name, value in attrs}
        relations = values.get("rel", "").lower().split()
        if "alternate" in relations and values.get("type", "").lower() in _FEED_TYPES and values.get("href"):
            self.feeds.append(values["href"].strip())


def discover_feed_urls(html: bytes, page_url: str) -> list[str]:
    """Feed URLs advertised by the page: absolute, deduplicated, in document order.

    Only http(s) links are kept; page content is treated as untrusted input.
    """
    collector = _LinkCollector()
    try:
        collector.feed(html.decode("utf-8", errors="replace"))
        collector.close()
    except Exception:  # severely broken HTML: return whatever was found so far
        pass
    found: list[str] = []
    for href in collector.feeds:
        try:
            absolute = urljoin(page_url, href)
        except ValueError:
            continue
        if absolute.lower().startswith(("http://", "https://")) and absolute not in found:
            found.append(absolute)
    return found
