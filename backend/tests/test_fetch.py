import httpx

from app.collector.fetch import fetch_feed
from feeds import make_client, ok

URL = "https://exemple.org/feed"
NO_SLEEP = lambda seconds: None  # noqa: E731


def test_ok_returns_content_and_validators():
    client, _ = make_client({URL: ok(b"<rss/>", etag='"v1"', **{"last-modified": "Fri, 03 May 2024 10:00:00 GMT"})})
    result = fetch_feed(client, URL, sleep=NO_SLEEP)
    assert (result.status, result.http_status, result.content) == ("ok", 200, b"<rss/>")
    assert result.etag == '"v1"' and result.last_modified == "Fri, 03 May 2024 10:00:00 GMT"


def test_conditional_headers_are_sent_and_304_means_not_modified():
    client, received = make_client({URL: lambda r: httpx.Response(304) if r.headers.get("if-none-match") else ok(b"x")})
    result = fetch_feed(client, URL, etag='"v1"', last_modified="Fri, 03 May 2024 10:00:00 GMT", sleep=NO_SLEEP)
    assert result.status == "not_modified" and result.content is None
    assert received[0].headers["if-none-match"] == '"v1"'
    assert received[0].headers["if-modified-since"] == "Fri, 03 May 2024 10:00:00 GMT"


def test_404_is_an_error_without_retry():
    client, received = make_client({URL: httpx.Response(404)})
    result = fetch_feed(client, URL, max_retries=3, sleep=NO_SLEEP)
    assert (result.status, result.http_status, result.error) == ("error", 404, "HTTP 404")
    assert len(received) == 1


def test_503_is_retried_then_succeeds():
    attempts = []

    def flaky(request):
        attempts.append(1)
        return httpx.Response(503) if len(attempts) < 3 else ok(b"<rss/>")

    client, _ = make_client({URL: flaky})
    assert fetch_feed(client, URL, max_retries=2, sleep=NO_SLEEP).status == "ok"
    assert len(attempts) == 3


def test_persistent_503_gives_error_after_all_retries():
    client, received = make_client({URL: httpx.Response(503)})
    result = fetch_feed(client, URL, max_retries=2, sleep=NO_SLEEP)
    assert (result.status, result.http_status) == ("error", 503)
    assert len(received) == 3


def test_timeout_and_network_errors_are_reported_not_raised():
    client, _ = make_client({URL: httpx.ReadTimeout("lent")})
    assert fetch_feed(client, URL, max_retries=1, sleep=NO_SLEEP).error == "délai dépassé"
    client, _ = make_client({URL: httpx.ConnectError("refusé")})
    assert "erreur réseau" in fetch_feed(client, URL, max_retries=0, sleep=NO_SLEEP).error


def test_backoff_waits_between_attempts():
    waits = []
    client, _ = make_client({URL: httpx.Response(500)})
    fetch_feed(client, URL, max_retries=2, backoff_seconds=2, sleep=waits.append)
    assert waits == [2, 4]
