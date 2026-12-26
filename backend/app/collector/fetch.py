"""Feed fetching: conditional GET, retries, and no propagated exceptions."""
from __future__ import annotations

import ipaddress
import socket
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urljoin, urlsplit

import httpx

MAX_FEED_BYTES = 15_000_000  # safeguard: reject feeds larger than 15 MB
MAX_REDIRECTS = 5
_REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_NAT64_WELL_KNOWN = ipaddress.IPv6Network("64:ff9b::/96")
_ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5"


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True only if ``ip`` is a globally routable unicast address."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _is_public_ip(ip.ipv4_mapped)
        if ip in _NAT64_WELL_KNOWN:
            return _is_public_ip(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    ):
        return False
    return ip.is_global


def is_public_url(url: str, *, resolve_dns: bool = False) -> bool:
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
        # Purely local check for non-canonical IPv4 literals (e.g. 0x7f000001, 127.1, 2130706433, 0177.0.0.1).
        try:
            packed = socket.inet_aton(host)
        except OSError:
            pass
        else:
            return _is_public_ip(ipaddress.IPv4Address(packed))
    else:
        return _is_public_ip(ip)

    if not resolve_dns:
        return True
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    if not infos:
        return False
    for info in infos:
        try:
            resolved_ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        if not _is_public_ip(resolved_ip):
            return False
    return True


@dataclass(frozen=True)
class FetchResult:
    status: str  # "ok" | "not_modified" | "error"
    http_status: int | None = None
    content: bytes | None = None
    etag: str | None = None
    last_modified: str | None = None
    error: str | None = None
    duration_ms: int = 0
    final_url: str | None = None


def make_client(collector_settings: dict) -> httpx.Client:
    """HTTP client configured from the [collector] section of settings.toml."""
    return httpx.Client(
        headers={"User-Agent": collector_settings["user_agent"], "Accept": _ACCEPT},
        timeout=httpx.Timeout(collector_settings["request_timeout_seconds"]),
        follow_redirects=False,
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
    resolve_dns: bool | None = None,
) -> FetchResult:
    """Download a feed. Never raises: every error becomes a ``FetchResult``.

    - Sends If-None-Match / If-Modified-Since if previously fetched (304 = unchanged).
    - Validates initial URL and every redirect hop against private/local addresses.
    - Retries (up to max_retries) on timeout, network error, 429, and 5xx.
    - Does not retry other errors (404, 403, etc.) where retrying would not help.
    """
    check_dns = (
        not allow_private_urls and not isinstance(getattr(client, "_transport", None), httpx.MockTransport)
    ) if resolve_dns is None else resolve_dns

    base_headers = {}
    if etag:
        base_headers["If-None-Match"] = etag
    if last_modified:
        base_headers["If-Modified-Since"] = last_modified

    started = time.monotonic()

    def elapsed_ms() -> int:
        return int((time.monotonic() - started) * 1000)

    if not allow_private_urls and not is_public_url(url, resolve_dns=check_dns):
        return FetchResult("error", error="local or private address rejected", duration_ms=0)

    last_error = "unknown failure"
    last_http_status: int | None = None
    for attempt in range(max_retries + 1):
        if attempt:
            sleep(backoff_seconds * attempt)
        current_url = url
        req_headers = dict(base_headers)
        hop = 0
        try:
            while True:
                if not allow_private_urls and not is_public_url(current_url, resolve_dns=check_dns):
                    error_msg = "redirect to a local or private address rejected" if hop else "local or private address rejected"
                    return FetchResult("error", error=error_msg, duration_ms=elapsed_ms())
                with client.stream("GET", current_url, headers=req_headers, follow_redirects=False) as response:
                    code = response.status_code
                    if code in _REDIRECT_STATUS:
                        location = response.headers.get("location")
                        if location:
                            if hop >= MAX_REDIRECTS:
                                return FetchResult("error", http_status=code, error="too many redirects", duration_ms=elapsed_ms())
                            try:
                                next_url = urljoin(current_url, location.strip())
                                prev_host = (urlsplit(current_url).hostname or "").rstrip(".").lower()
                                next_host = (urlsplit(next_url).hostname or "").rstrip(".").lower()
                            except ValueError:
                                return FetchResult("error", http_status=code, error="invalid redirect URL", duration_ms=elapsed_ms())
                            if next_host != prev_host:
                                req_headers.pop("If-None-Match", None)
                                req_headers.pop("If-Modified-Since", None)
                            current_url = next_url
                            hop += 1
                            continue
                    if code == 304:
                        return FetchResult("not_modified", http_status=code, final_url=current_url, duration_ms=elapsed_ms())
                    if code == 200:
                        content_length = response.headers.get("content-length")
                        if content_length:
                            try:
                                if int(content_length.strip()) > MAX_FEED_BYTES:
                                    return FetchResult("error", http_status=code, error="feed too large", duration_ms=elapsed_ms())
                            except ValueError:
                                pass
                        buf = bytearray()
                        for chunk in response.iter_bytes(chunk_size=65536):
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
                            final_url=current_url,
                        )
                    last_error, last_http_status = f"HTTP {code}", code
                    break
        except httpx.TimeoutException:
            last_error, last_http_status = "timeout", None
            continue
        except httpx.TransportError as error:
            last_error, last_http_status = f"network error ({type(error).__name__})", None
            continue
        except (httpx.HTTPError, httpx.InvalidURL) as error:  # unreadable body, invalid URL, etc.
            return FetchResult("error", error=f"HTTP error ({type(error).__name__})", duration_ms=elapsed_ms())

        if code not in _RETRYABLE_STATUS:
            break
    return FetchResult("error", http_status=last_http_status, error=last_error, duration_ms=elapsed_ms())
