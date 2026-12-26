"""Tests for OPML import/export, normalized feed_url deduplication, Ollama model selector, and shared DB queries."""
from __future__ import annotations

import tomllib
import xml.etree.ElementTree as ET

import pytest

from apihelp import add_folder, add_source, open_db
from app.api import queries as api_queries
from app.collector.opml import OpmlEntry, OpmlError, parse_opml, render_opml
from app.db import queries as db_queries
from feeds import ok, rss


# ------------------------------------------------------------------ OPML unit tests


def test_render_opml_groups_active_sources_and_unfiled_as_valid_opml_2():
    folders = [
        {"id": 1, "name": "Science"},
        {"id": 2, "name": "Empty Folder"},
    ]
    sources = [
        {"name": "Quanta", "feed_url": "https://quantamagazine.org/feed/", "site_url": "https://quantamagazine.org", "folder_id": 1},
        {"name": "Unfiled News", "feed_url": "https://unfiled.example.org/rss", "site_url": None, "folder_id": None},
        {"name": "Orphan Folder", "feed_url": "https://orphan.example.org/rss", "site_url": None, "folder_id": 999},
    ]

    xml = render_opml(folders, sources, title="My Feeds")
    assert xml.startswith("<?xml")
    root = ET.fromstring(xml)
    assert root.tag == "opml"
    assert root.attrib["version"] == "2.0"
    assert root.findtext("head/title") == "My Feeds"

    body = root.find("body")
    assert body is not None
    top = list(body)
    # Empty folder is omitted; Science folder + 2 unfiled feeds remain.
    assert len(top) == 3
    science = top[0]
    assert science.attrib["text"] == "Science"
    assert len(science) == 1
    assert science[0].attrib["xmlUrl"] == "https://quantamagazine.org/feed/"
    assert science[0].attrib["htmlUrl"] == "https://quantamagazine.org"
    assert top[1].attrib["xmlUrl"] == "https://unfiled.example.org/rss"
    assert "htmlUrl" not in top[1].attrib
    assert top[2].attrib["xmlUrl"] == "https://orphan.example.org/rss"


def test_parse_opml_nested_folders_flat_feeds_and_case_insensitive_attrs():
    opml_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <opml version="2.0">
      <head><title>Export</title></head>
      <body>
        <outline TEXT="Science">
          <outline text="Quanta" XMLURL="https://quantamagazine.org/feed/" HTMLURL="https://quantamagazine.org" />
          <outline text="Nested Group">
            <outline TITLE="Physics World" xmlurl="https://physicsworld.com/feed/" />
          </outline>
        </outline>
        <outline xmlUrl="https://flat.example.org/rss" />
      </body>
    </opml>
    """
    entries = parse_opml(opml_xml)
    assert entries == [
        OpmlEntry(
            name="Quanta",
            feed_url="https://quantamagazine.org/feed/",
            site_url="https://quantamagazine.org",
            folder="Science",
        ),
        OpmlEntry(
            name="Physics World",
            feed_url="https://physicsworld.com/feed/",
            site_url=None,
            folder="Nested Group",
        ),
        OpmlEntry(
            name="https://flat.example.org/rss",
            feed_url="https://flat.example.org/rss",
            site_url=None,
            folder=None,
        ),
    ]


@pytest.mark.parametrize(
    "bad_xml",
    [
        "",
        "   ",
        '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><opml><body></body></opml>',
        '<?xml version="1.0"?><!ENTITY x "y"><opml><body></body></opml>',
        "<opml><body><outline",
        "<rss><channel></channel></rss>",
        "<opml><head/></opml>",
    ],
)
def test_parse_opml_rejects_invalid_and_dtd_documents(bad_xml):
    with pytest.raises(OpmlError):
        parse_opml(bad_xml)


# ------------------------------------------------------------------ OPML API tests


def test_export_opml_returns_xml_attachment_and_excludes_archived(api):
    db = open_db(api)
    try:
        fid = add_folder(db, "Science")
        add_source(db, "Active Science", "https://science.example.org/rss", folder_id=fid, site_url="https://science.example.org")
        add_source(db, "Active Unfiled", "https://unfiled.example.org/rss")
        add_source(db, "Archived Feed", "https://archived.example.org/rss", archived_at="2026-01-01T00:00:00Z")
    finally:
        db.close()

    resp = api.get("/api/sources/opml")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/xml")
    assert "attachment" in resp.headers["content-disposition"]
    assert resp.headers["x-content-type-options"] == "nosniff"

    entries = parse_opml(resp.text)
    assert [(e.name, e.feed_url, e.folder) for e in entries] == [
        ("Active Science", "https://science.example.org/rss", "Science"),
        ("Active Unfiled", "https://unfiled.example.org/rss", None),
    ]


def test_import_opml_creates_folders_reuses_case_insensitive_skips_dups_and_counts_invalid(api):
    db = open_db(api)
    try:
        add_folder(db, "Science")
        add_source(db, "Existing", "https://example.org/rss")
    finally:
        db.close()

    opml_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <opml version="2.0">
      <head><title>Import</title></head>
      <body>
        <outline text="science">
          <outline text="New Science" xmlUrl="https://newscience.example.org/feed" htmlUrl="https://newscience.example.org" />
          <outline text="Duplicate Variant" xmlUrl="https://Example.org/rss/" />
        </outline>
        <outline text="Tech">
          <outline text="Tech Blog" xmlUrl="https://tech.example.org/feed" />
          <outline text="JS Bad" xmlUrl="javascript:alert(1)" />
          <outline text="Private Bad" xmlUrl="http://127.0.0.1/feed" />
        </outline>
        <outline text="Unfiled Feed" xmlUrl="https://unfiled.example.org/feed" />
        <outline text="Dup Inside Import" xmlUrl="https://UNFILED.EXAMPLE.ORG/feed/" />
      </body>
    </opml>
    """
    resp = api.post("/api/sources/opml", json={"xml": opml_xml})
    assert resp.status_code == 200
    assert resp.json() == {
        "added": 3,
        "skipped": 2,
        "invalid": 2,
        "folders_created": 1,
    }

    folders = api.get("/api/folders").json()
    assert sorted(f["name"] for f in folders) == ["Science", "Tech"]
    sources = {s["name"]: s for s in api.get("/api/sources").json()}
    assert set(sources) == {"Existing", "New Science", "Tech Blog", "Unfiled Feed"}
    science_id = next(f["id"] for f in folders if f["name"] == "Science")
    tech_id = next(f["id"] for f in folders if f["name"] == "Tech")
    assert sources["New Science"]["folder_id"] == science_id
    assert sources["Tech Blog"]["folder_id"] == tech_id
    assert sources["Unfiled Feed"]["folder_id"] is None


@pytest.mark.parametrize(
    "bad_xml",
    [
        '<!DOCTYPE opml [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><opml><body></body></opml>',
        "<opml><body><broken>",
    ],
)
def test_import_opml_rejects_xxe_and_malformed_xml_with_422(api, bad_xml):
    resp = api.post("/api/sources/opml", json={"xml": bad_xml})
    assert resp.status_code == 422


# ------------------------------------------------------------------ Normalized feed_url deduplication


def test_source_create_and_preview_deduplicate_normalized_feed_url(api, feed_routes):
    created = api.post("/api/sources", json={"name": "Example", "feed_url": "https://example.org/rss"})
    assert created.status_code == 201
    source_id = created.json()["id"]

    dup = api.post("/api/sources", json={"name": "Example Variant", "feed_url": "https://Example.org/rss/"})
    assert dup.status_code == 409
    assert dup.json()["detail"]["existing_source_id"] == source_id

    feed_routes["https://example.org/rss/"] = ok(rss([{"title": "Item", "link": "https://example.org/1"}], title="Example"))
    preview = api.post("/api/sources/preview", json={"url": "https://Example.org/rss/"})
    assert preview.status_code == 200
    assert preview.json()["existing_source_id"] == source_id
    assert preview.json()["existing_source_archived"] is False


# ------------------------------------------------------------------ Ollama model selector


def test_settings_ollama_model_selector_get_put_and_validation(api, llm, tmp_path):
    llm.models = ["fake:model", "qwen3:8b", "llama3:8b"]

    initial = api.get("/api/settings")
    assert initial.status_code == 200
    body = initial.json()
    assert body["ollama_model"] == api.app_instance.state.settings["ollama"]["model"]
    assert body["available_models"] == ["fake:model", "qwen3:8b", "llama3:8b"]

    updated = api.put("/api/settings", json={"ollama_model": "qwen3:8b"})
    assert updated.status_code == 200
    assert updated.json()["ollama_model"] == "qwen3:8b"
    assert api.app_instance.state.settings["ollama"]["model"] == "qwen3:8b"
    assert llm.model == "qwen3:8b"

    local_toml = tmp_path / "settings.local.toml"
    assert local_toml.is_file()
    persisted = tomllib.loads(local_toml.read_text(encoding="utf-8"))
    assert persisted["ollama"]["model"] == "qwen3:8b"

    # Reject blank and control characters
    assert api.put("/api/settings", json={"ollama_model": "   "}).status_code == 422
    assert api.put("/api/settings", json={"ollama_model": "qwen3\n8b"}).status_code == 422
    assert api.put("/api/settings", json={"ollama_model": "qwen3\x008b"}).status_code == 422


# ------------------------------------------------------------------ Architecture cleanup check


def test_api_queries_reexports_db_queries_identically():
    names = [
        "SORT_KEY",
        "_UNREAD_REPRESENTATIVE",
        "article_evaluation",
        "favorites_count",
        "hydrate_articles",
        "sources_of",
        "total_unread",
        "unread_by_folder",
        "unread_by_source",
    ]
    for name in names:
        assert hasattr(db_queries, name), f"app.db.queries missing {name}"
        assert hasattr(api_queries, name), f"app.api.queries missing {name}"
        assert getattr(api_queries, name) is getattr(db_queries, name), f"{name} mismatch between app.api.queries and app.db.queries"
