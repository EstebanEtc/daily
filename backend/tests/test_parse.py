from datetime import datetime, timezone

import pytest

from app.collector.parse import FeedParseError, parse_feed
from feeds import rss

NOW = datetime(2024, 6, 1, tzinfo=timezone.utc)
ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom</title><id>urn:x</id><updated>2024-05-02T10:00:00Z</updated>
<entry><title>First  atom\n entry</title><id>urn:uuid:1</id>
<link rel="alternate" href="https://example.org/atom/1?utm_source=feed"/>
<updated>2024-05-02T10:00:00Z</updated><summary>&lt;p&gt;Atom &lt;i&gt;summary&lt;/i&gt;&lt;/p&gt;</summary>
<author><name>Ada</name></author></entry></feed>""".encode("utf-8")


def test_parse_rss_normalizes_entries():
    content = rss([{
        "title": "  The <b>title</b> &amp; more ", "link": "https://example.org/a?utm_medium=rss",
        "description": "<p>Original <em>text</em></p>", "pub": "Fri, 03 May 2024 14:30:05 GMT",
        "image": "https://example.org/i.jpg",
    }])
    parsed = parse_feed(content, language="fr", now=NOW)
    (article,) = parsed.articles
    assert article.title == "The title & more"
    assert article.canonical_url == "https://example.org/a"
    assert article.description == "Original text"
    assert article.published_at == "2024-05-03T14:30:05Z"
    assert article.image_url == "https://example.org/i.jpg"
    assert article.language == "fr"
    assert parsed.warning is None


def test_parse_atom():
    (article,) = parse_feed(ATOM, now=NOW).articles
    assert article.canonical_url == "https://example.org/atom/1"
    assert article.title == "First atom entry"
    assert article.description == "Atom summary"
    assert article.author == "Ada"
    assert article.published_at == "2024-05-02T10:00:00Z"


def test_entries_without_link_or_title_are_skipped_and_counted():
    content = rss([
        {"title": "No link", "description": "x"},
        {"link": "https://example.org/no-title"},
        {"title": "   ", "link": "https://example.org/blank-title"},
        {"title": "Relative link", "link": "ftp://example.org/x"},
        {"title": "Valid", "link": "https://example.org/ok"},
    ])
    parsed = parse_feed(content, now=NOW)
    assert [a.title for a in parsed.articles] == ["Valid"]
    assert parsed.skipped == {"missing link": 1, "missing title": 2, "invalid link": 1}


def test_max_articles_limits_entries():
    content = rss([{"title": f"T {i}", "link": f"https://example.org/{i}"} for i in range(10)])
    assert len(parse_feed(content, max_articles=3, now=NOW).articles) == 3


def test_valid_but_empty_feed():
    assert parse_feed(rss([]), now=NOW).articles == []


def test_html_page_is_not_a_feed():
    with pytest.raises(FeedParseError):
        parse_feed(b"<html><body><h1>Access denied</h1></body></html>")


def test_garbage_is_not_a_feed():
    with pytest.raises(FeedParseError):
        parse_feed(b"\x00\x01 not xml")


def test_malformed_but_readable_feed_is_accepted_with_warning():
    broken = rss([{"title": "Readable", "link": "https://example.org/ok"}]).replace(
        b"</channel></rss>", b"<oops></channel></rss>"
    )
    parsed = parse_feed(broken, now=NOW)
    assert [a.title for a in parsed.articles] == ["Readable"]
    assert parsed.warning is not None


def test_missing_date_is_none_and_future_date_is_dropped():
    content = rss([
        {"title": "Undated", "link": "https://example.org/1"},
        {"title": "In the future", "link": "https://example.org/2", "pub": "Mon, 01 Jan 2099 00:00:00 GMT"},
    ])
    assert [a.published_at for a in parse_feed(content, now=NOW).articles] == [None, None]


BBC_STYLE = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:media="http://search.yahoo.com/mrss/" xmlns:atom="http://www.w3.org/2005/Atom" version="2.0">
<channel><title>BBC News</title><link>https://www.bbc.co.uk/news/world</link><description>BBC</description>
<item><title><![CDATA[Ceasefire talks resume in Geneva]]></title>
<description><![CDATA[Negotiators return to the table &amp; hope for progress.]]></description>
<link>https://www.bbc.com/news/articles/c1?at_medium=RSS&amp;at_campaign=rss</link>
<guid isPermaLink="false">https://www.bbc.com/news/articles/c1#0</guid>
<pubDate>Sat, 04 May 2024 09:12:00 GMT</pubDate>
<media:thumbnail width="240" height="135" url="https://ichef.bbci.co.uk/news/240/cpsprodpb/1.jpg"/></item>
</channel></rss>""".encode("utf-8")


def test_bbc_style_feed_with_cdata_media_thumbnail_and_tracking_params():
    (article,) = parse_feed(BBC_STYLE, language="en", now=NOW).articles
    assert article.title == "Ceasefire talks resume in Geneva"
    assert article.description == "Negotiators return to the table & hope for progress."
    assert article.canonical_url == "https://www.bbc.com/news/articles/c1"
    assert article.image_url == "https://ichef.bbci.co.uk/news/240/cpsprodpb/1.jpg"
    assert article.published_at == "2024-05-04T09:12:00Z"


@pytest.mark.parametrize("content", [b"", b"   \n", b"<?xml version='1.0'?>"])
def test_empty_or_structureless_content_is_a_parse_error_not_a_crash(content):
    """Regression: a feed returning 200 with an empty body raised AttributeError."""
    with pytest.raises(FeedParseError):
        parse_feed(content)
