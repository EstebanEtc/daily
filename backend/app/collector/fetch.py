"""Feed fetching: conditional GET, retries, and no propagated exceptions."""
from __future__ import annotations

import ipaddress
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlsplit

import httpx

MAX_FEED_BYTES = 15_000_000  # safeguard: reject feeds larger than 15 MB
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5"


def is_public_url(url: str) -> bool:
    """Check that a URL is http(s) and does not target localhost, .local/.internal, or a private IP."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    if parts.scheme.lower() not in ("http", "https"):
        return False
    host = (parts.hostname or "").rstrip(".").lower()
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True
    return ip.is_global


@dataclass(frozen=True)
class FetchResult:
    status: str  # "ok" | "not_modified" | "error"
    http_status: int | None = None
    content: bytes | None = None
    etag: str | None = None
    last_modified: str | None = None
    error: str | None = None
    duration_ms: int = 0


def make_client(collector_settings: dict) -> httpx.Client:
    """HTTP client configured from the [collector] section of settings.toml."""
    return httpx.Client(
        headers={"User-Agent": collector_settings["user_agent"], "Accept": _ACCEPT},
        timeout=httpx.Timeout(collector_settings["request_timeout_seconds"]),
        follow_redirects=True,
    )


def fetch_feed(
    client: httpx.Client,
    url: str,
    etag: str | None = None,
    last_modified: str | None = None,
    max_retries: int = 2,
    backoff_seconds: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
    allow_private_urls: bool = False,
) -> FetchResult:
    """Download a feed. Never raises: every error becomes a ``FetchResult``.

    - Sends If-None-Match / If-Modified-Since if previously fetched (304 = unchanged).
    - Retries (up to max_retries) on timeout, network error, 429, and 5xx.
    - Does not retry other errors (404, 403, etc.) where retrying would not help.
    """
    if not allow_private_urls and not is_public_url(url):
        return FetchResult("error", error="local or private address rejected", duration_ms=0)

    headers = {}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    started = time.monotonic()

    def elapsed_ms() -> int:
        return int((time.monotonic() - started) * 1000)

    last_error = "unknown failure"
    last_http_status: int | None = None
    for attempt in range(max_retries + 1):
        if attempt:
            sleep(backoff_seconds * attempt)
        try:
            with client.stream("GET", url, headers=headers) as response:
                if not allow_private_urls and not is_public_url(str(response.url)):
                    return FetchResult("error", error="redirect to a local or private address rejected", duration_ms=elapsed_ms())
                code = response.status_code
                if code == 304:
                    return FetchResult("not_modified", http_status=code, duration_ms=elapsed_ms())
                if code == 200:
                    buf = bytearray()
                    for chunk in response.iter_bytes():
                        buf.extend(chunk)
                        if len(buf) > MAX_FEED_BYTES:
                            return FetchResult("error", http_status=code, error="feed too large", duration_ms=elapsed_ms())
                    return FetchResult(
                        "ok",
                        http_status=code,
                        content=bytes(buf),
                        etag=response.headers.get("etag"),
                        last_modified=response.headers.get("last-modified"),
                        duration_ms=elapsed_ms(),
                    )
                last_error, last_http_status = f"HTTP {code}", code
        except httpx.TimeoutException:
            last_error, last_http_status = "timeout", None
            continue
        except httpx.TransportError as error:
            last_error, last_http_status = f"network error ({type(error).__name__})", None
            continue
        except httpx.HTTPError as error:  # infinite redirects, unreadable body, etc.
            return FetchResult("error", error=f"HTTP error ({type(error).__name__})", duration_ms=elapsed_ms())

        if code not in _RETRYABLE_STATUS:
            break
    return FetchResult("error", http_status=last_http_status, error=last_error, duration_ms=elapsed_ms())
