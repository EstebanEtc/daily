"""Autodécouverte de flux : retrouve l'adresse du flux RSS/Atom à partir d'une page HTML (<link rel="alternate">)."""
from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urljoin

_FEED_TYPES = ("application/rss+xml", "application/atom+xml", "application/feed+json")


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
    """Adresses de flux annoncées par la page, absolues, sans doublon, dans l'ordre de la page.

    Seuls les liens http(s) sont retenus ; la page est une donnée non fiable.
    """
    collector = _LinkCollector()
    try:
        collector.feed(html.decode("utf-8", errors="replace"))
        collector.close()
    except Exception:  # HTML très cassé : on renvoie ce qui a été trouvé jusque-là
        pass
    found: list[str] = []
    for href in collector.feeds:
        absolute = urljoin(page_url, href)
        if absolute.lower().startswith(("http://", "https://")) and absolute not in found:
            found.append(absolute)
    return found
