from datetime import datetime, timezone
from time import struct_time

import pytest

from app.collector.normalize import (
    canonicalize_url, clean_text, title_key, to_utc_iso, url_hash, url_key, word_count,
)


def test_canonicalize_removes_tracking_and_fragment():
    assert canonicalize_url("HTTPS://Example.ORG/a/b?utm_source=x&id=3&fbclid=zz#top") == "https://example.org/a/b?id=3"


def test_canonicalize_bbc_style_tracking():
    url = "https://www.bbc.com/news/articles/c123?at_medium=RSS&at_campaign=rss"
    assert canonicalize_url(url) == "https://www.bbc.com/news/articles/c123"


def test_canonicalize_sorts_params_and_drops_default_port():
    assert canonicalize_url("https://example.org:443/p?b=2&a=1") == "https://example.org/p?a=1&b=2"
    assert canonicalize_url("http://example.org:8080/p") == "http://example.org:8080/p"


def test_canonicalize_keeps_scheme_and_path_for_opening_the_article():
    assert canonicalize_url("http://example.org/a/") == "http://example.org/a/"
    assert canonicalize_url("https://example.org") == "https://example.org/"


@pytest.mark.parametrize("bad", ["", "ftp://example.org/x", "/relative/only", "https://", "https://h:abc/x"])
def test_canonicalize_rejects_invalid_urls(bad):
    with pytest.raises(ValueError):
        canonicalize_url(bad)


def test_hash_is_identical_across_scheme_slash_and_tracking_variants():
    variants = [
        "http://example.org/article/42",
        "https://example.org/article/42/",
        "https://EXAMPLE.org/article/42?utm_campaign=rss#comments",
    ]
    hashes = {url_hash(canonicalize_url(variant)) for variant in variants}
    assert len(hashes) == 1
    assert url_hash(canonicalize_url("https://example.org/article/43")) not in hashes


def test_url_key_keeps_meaningful_query():
    assert url_key("https://example.org/read?id=7") != url_key("https://example.org/read?id=8")


def test_clean_text_strips_html_and_entities_but_keeps_wording():
    raw = "<p>The <b>black hole</b> &amp; l&#39;étoile</p><script>alert(1)</script><p>Continued&nbsp;here</p>"
    assert clean_text(raw) == "The black hole & l'étoile Continued here"


def test_clean_text_keeps_plain_text_with_angle_bracket():
    assert clean_text("  a <  b   and c ") == "a < b and c"
    assert clean_text(None) == "" and clean_text("") == ""


def test_title_key_ignores_case_accents_and_punctuation():
    assert title_key("L’ONU : « Réunion d’urgence » !") == title_key("l onu reunion d urgence")
    assert word_count(title_key("One two, three… four")) == 4


def test_title_key_keeps_non_latin_letters():
    assert title_key("量子 コンピュータ") != ""


def test_to_utc_iso():
    parsed = struct_time((2024, 5, 3, 14, 30, 5, 0, 0, 0))
    assert to_utc_iso(parsed) == "2024-05-03T14:30:05Z"
    assert to_utc_iso(None) is None


def test_future_dates_are_discarded():
    now = datetime(2024, 5, 3, tzinfo=timezone.utc)
    assert to_utc_iso(struct_time((2024, 5, 3, 20, 0, 0, 0, 0, 0)), now) == "2024-05-03T20:00:00Z"  # < 1 day
    assert to_utc_iso(struct_time((2024, 6, 1, 0, 0, 0, 0, 0, 0)), now) is None
