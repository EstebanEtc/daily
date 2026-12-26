"""Test helpers: RSS/Atom feed factory and mock HTTP client (no network access)."""
from __future__ import annotations

from xml.sax.saxutils import escape

import httpx


def rss(items: list[dict], title: str = "Test feed") -> bytes:
    """Build an RSS 2.0 feed. Each item: title, link, description, pub (RFC 822), image."""
    body = []
    for item in items:
        parts = [f"<title>{escape(item['title'])}</title>"] if item.get("title") is not None else []
        if item.get("link"):
            parts.append(f"<link>{escape(item['link'])}</link>")
        if item.get("description"):
            parts.append(f"<description>{escape(item['description'])}</description>")
        if item.get("pub"):
            parts.append(f"<pubDate>{item['pub']}</pubDate>")
        if item.get("image"):
            parts.append(f'<enclosure url="{item["image"]}" type="image/jpeg" length="1"/>')
        body.append("<item>" + "".join(parts) + "</item>")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
        f"<title>{escape(title)}</title><link>https://example.org</link><description>t</description>"
        + "".join(body)
        + "</channel></rss>"
    )
    return xml.encode("utf-8")


def make_client(routes: dict) -> tuple[httpx.Client, list[httpx.Request]]:
    """Mock HTTP client. ``routes``: URL -> httpx.Response, exception, or callable(request).

    Returns the client and the mutable list of received requests for inspection.
    """
    received: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        route = routes.get(str(request.url))
        if route is None:
            return httpx.Response(404, text="not found")
        if callable(route):
            route = route(request)
        if isinstance(route, Exception):
            raise route
        return route

    return httpx.Client(transport=httpx.MockTransport(handler)), received


def ok(content: bytes, **headers) -> httpx.Response:
    return httpx.Response(200, content=content, headers=headers)
