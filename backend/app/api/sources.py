"""RSS source routes: list, OPML import/export, preview before adding, create, update, archive."""
from __future__ import annotations

import sqlite3
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from app.api.deps import DB
from app.api.models import (
    OpmlImportRequest, OpmlImportResult, PreviewOut, PreviewRequest, SourceCreate, SourceOut, SourcePatch,
)
from app.api.queries import unread_by_source
from app.collector.discover import discover_feed_urls
from app.collector.fetch import fetch_feed, is_public_url
from app.collector.normalize import canonicalize_url, url_key
from app.collector.opml import OpmlError, parse_opml, render_opml
from app.collector.parse import FeedParseError, ParsedFeed, parse_feed
from app.core.timeutil import utc_now_iso

router = APIRouter(prefix="/api/sources", tags=["sources"])

_SELECT = """SELECT s.*, (SELECT COUNT(*) FROM article_sources x WHERE x.source_id = s.id) AS article_count
             FROM sources s"""


def _row_to_out(row: sqlite3.Row, unread: dict[int, int]) -> dict:
    return {
        "id": row["id"], "name": row["name"], "feed_url": row["feed_url"], "site_url": row["site_url"],
        "folder_id": row["folder_id"], "language": row["language"], "is_active": bool(row["is_active"]),
        "archived_at": row["archived_at"], "last_fetched_at": row["last_fetched_at"],
        "last_status": row["last_status"], "consecutive_failures": row["consecutive_failures"],
        "article_count": row["article_count"], "unread_count": unread.get(row["id"], 0),
    }


def _get(db: sqlite3.Connection, source_id: int) -> dict:
    row = db.execute(f"{_SELECT} WHERE s.id = ?", (source_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "source not found")
    return _row_to_out(row, unread_by_source(db))


def _validate_http_url(url: str, *, allow_private: bool = False) -> str:
    try:
        parts = urlsplit(url)
    except ValueError as error:
        raise HTTPException(422, "URL must start with http:// or https://") from error
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise HTTPException(422, "URL must start with http:// or https://")
    if not allow_private and not is_public_url(url):
        raise HTTPException(422, "URL must be a public http(s) URL")
    return url


def _require_folder(db: sqlite3.Connection, folder_id: int | None) -> None:
    if folder_id is not None and db.execute("SELECT 1 FROM folders WHERE id = ?", (folder_id,)).fetchone() is None:
        raise HTTPException(422, f"folder {folder_id} not found")


def _safe_url_key(url: str) -> str | None:
    try:
        return url_key(canonicalize_url(url))
    except ValueError:
        return None


def _existing_feed_by_url_key(db: sqlite3.Connection, feed_url: str) -> sqlite3.Row | None:
    exact = db.execute("SELECT id, feed_url, archived_at FROM sources WHERE feed_url = ?", (feed_url,)).fetchone()
    if exact is not None:
        return exact
    target = _safe_url_key(feed_url)
    if target is None:
        return None
    for row in db.execute("SELECT id, feed_url, archived_at FROM sources").fetchall():
        if _safe_url_key(row["feed_url"]) == target:
            return row
    return None


@router.get("/opml", summary="Export active sources as OPML 2.0")
def export_opml(db: DB) -> Response:
    folders = [
        dict(row)
        for row in db.execute("SELECT id, name, position FROM folders ORDER BY position, name COLLATE NOCASE").fetchall()
    ]
    sources = [
        dict(row)
        for row in db.execute(
            "SELECT id, name, feed_url, site_url, folder_id FROM sources"
            " WHERE archived_at IS NULL ORDER BY name COLLATE NOCASE"
        ).fetchall()
    ]
    xml = render_opml(folders, sources)
    return Response(
        content=xml,
        media_type="application/xml; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="daily-sources.opml"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/opml", response_model=OpmlImportResult, summary="Import subscriptions from OPML 2.0")
def import_opml(body: OpmlImportRequest, request: Request, db: DB) -> dict:
    try:
        entries = parse_opml(body.xml)
    except OpmlError as error:
        raise HTTPException(422, str(error)) from error

    allow_private = bool(request.app.state.settings["collector"].get("allow_private_urls", False))
    existing_rows = db.execute("SELECT feed_url FROM sources").fetchall()
    seen_urls = {row["feed_url"] for row in existing_rows}
    seen_keys = {key for row in existing_rows if (key := _safe_url_key(row["feed_url"])) is not None}

    folder_rows = db.execute("SELECT id, name, position FROM folders").fetchall()
    folders_by_name = {row["name"].casefold(): row["id"] for row in folder_rows}
    next_position = max((row["position"] for row in folder_rows), default=-1) + 1

    added = 0
    skipped = 0
    invalid = 0
    folders_created = 0

    for entry in entries:
        feed_url = entry.feed_url.strip()
        if len(feed_url) < 8 or len(feed_url) > 2000:
            invalid += 1
            continue
        try:
            _validate_http_url(feed_url, allow_private=allow_private)
        except HTTPException:
            invalid += 1
            continue

        key = _safe_url_key(feed_url)
        if feed_url in seen_urls or (key is not None and key in seen_keys):
            skipped += 1
            continue

        site_url: str | None = None
        if entry.site_url:
            candidate = entry.site_url.strip()
            if candidate and len(candidate) <= 2000:
                try:
                    site_url = _validate_http_url(candidate, allow_private=True)
                except HTTPException:
                    site_url = None

        folder_id: int | None = None
        if entry.folder:
            folder_name = entry.folder.strip()[:80]
            if folder_name:
                lookup = folder_name.casefold()
                if lookup in folders_by_name:
                    folder_id = folders_by_name[lookup]
                else:
                    row = db.execute("SELECT id FROM folders WHERE name = ? COLLATE NOCASE", (folder_name,)).fetchone()
                    if row is not None:
                        folder_id = row["id"]
                    else:
                        folder_id = db.execute(
                            "INSERT INTO folders (name, position) VALUES (?, ?)", (folder_name, next_position)
                        ).lastrowid
                        next_position += 1
                        folders_created += 1
                    folders_by_name[lookup] = folder_id

        name = (entry.name.strip() or feed_url)[:120]
        db.execute(
            "INSERT INTO sources (name, feed_url, site_url, folder_id) VALUES (?, ?, ?, ?)",
            (name, feed_url, site_url, folder_id),
        )
        seen_urls.add(feed_url)
        if key is not None:
            seen_keys.add(key)
        added += 1

    if added or folders_created:
        db.commit()
    return {
        "added": added,
        "skipped": skipped,
        "invalid": invalid,
        "folders_created": folders_created,
    }


@router.get("", response_model=list[SourceOut], summary="List sources")
def list_sources(db: DB, include_archived: bool = False) -> list[dict]:
    where = "" if include_archived else "WHERE s.archived_at IS NULL"
    unread = unread_by_source(db)
    rows = db.execute(f"{_SELECT} {where} ORDER BY s.name COLLATE NOCASE").fetchall()
    return [_row_to_out(row, unread) for row in rows]


def _load_feed(
    client: httpx.Client, url: str, max_articles: int, *, allow_private: bool = False
) -> tuple[str, str | None, ParsedFeed]:
    """Download and parse ``url``. If it is a web page advertising a feed, use that feed.

    Returns ``(feed_url, origin_page_if_discovered, parsed_feed)``.
    """
    result = fetch_feed(client, url, max_retries=1, backoff_seconds=1, allow_private_urls=allow_private)
    if result.status != "ok":
        raise HTTPException(502, f"unreachable URL: {result.error}")
    try:
        return url, None, parse_feed(result.content, None, max_articles)
    except FeedParseError as error:
        candidates = discover_feed_urls(result.content, getattr(result, "final_url", None) or url)
        for candidate in candidates[:3]:
            found = fetch_feed(client, candidate, max_retries=1, backoff_seconds=1, allow_private_urls=allow_private)
            if found.status == "ok":
                try:
                    return candidate, url, parse_feed(found.content, None, max_articles)
                except FeedParseError:
                    continue
        hint = "" if candidates else " (no feed advertised by this page)"
        raise HTTPException(422, f"not a valid RSS/Atom feed: {error}{hint}") from error


@router.post("/preview", response_model=PreviewOut, summary="Preview a feed before adding it (read-only)")
def preview(body: PreviewRequest, request: Request, db: DB) -> dict:
    """Accepts a feed URL or a website URL: if a webpage, the feed URL is auto-discovered from the page."""
    collector_cfg = request.app.state.settings["collector"]
    allow_private = bool(collector_cfg.get("allow_private_urls", False))
    url = _validate_http_url(body.url, allow_private=allow_private)
    client = request.app.state.http_client_factory()
    try:
        feed_url, discovered_from, parsed = _load_feed(
            client, url, collector_cfg["max_articles_per_feed"], allow_private=allow_private
        )
    finally:
        client.close()
    articles = parsed.articles
    dates = [article.published_at for article in articles if article.published_at]
    existing = _existing_feed_by_url_key(db, feed_url)
    return {
        "feed_url": feed_url,
        "discovered_from": discovered_from,
        "title": parsed.title,
        "language": parsed.language,
        "article_count": len(articles),
        "with_description": sum(1 for article in articles if article.description),
        "latest_published_at": max(dates) if dates else None,
        "sample": [{"title": a.title, "published_at": a.published_at} for a in articles[:3]],
        "warning": parsed.warning,
        "existing_source_id": existing["id"] if existing else None,
        "existing_source_archived": bool(existing and existing["archived_at"]),
    }


@router.post("", response_model=SourceOut, status_code=201, summary="Add a source")
def create_source(body: SourceCreate, request: Request, db: DB) -> dict:
    allow_private = bool(request.app.state.settings["collector"].get("allow_private_urls", False))
    _validate_http_url(body.feed_url, allow_private=allow_private)
    if body.site_url is not None:
        _validate_http_url(body.site_url, allow_private=True)
    _require_folder(db, body.folder_id)
    existing = _existing_feed_by_url_key(db, body.feed_url)
    if existing is not None:
        raise HTTPException(
            409,
            detail={
                "message": "this source already exists" + (" (archived: restore it)" if existing["archived_at"] else ""),
                "existing_source_id": existing["id"],
                "archived": existing["archived_at"] is not None,
            },
        )
    try:
        source_id = db.execute(
            "INSERT INTO sources (name, feed_url, site_url, language, folder_id) VALUES (?, ?, ?, ?, ?)",
            (body.name, body.feed_url, body.site_url, body.language, body.folder_id),
        ).lastrowid
    except sqlite3.IntegrityError as error:
        existing = _existing_feed_by_url_key(db, body.feed_url)
        raise HTTPException(
            409,
            detail={
                "message": "this source already exists" + (" (archived: restore it)" if existing and existing["archived_at"] else ""),
                "existing_source_id": existing["id"] if existing else None,
                "archived": bool(existing and existing["archived_at"]),
            },
        ) from error
    db.commit()
    return _get(db, source_id)


@router.patch("/{source_id}", response_model=SourceOut, summary="Update a source")
def patch_source(source_id: int, body: SourcePatch, db: DB) -> dict:
    _get(db, source_id)  # 404 if missing
    changes = body.model_fields_set
    updates: dict[str, object] = {}
    if "name" in changes and body.name is not None:
        updates["name"] = body.name
    if "language" in changes:
        updates["language"] = body.language
    if "folder_id" in changes:
        _require_folder(db, body.folder_id)
        updates["folder_id"] = body.folder_id
    if "is_active" in changes and body.is_active is not None:
        updates["is_active"] = int(body.is_active)
    if "archived" in changes and body.archived is not None:
        updates["archived_at"] = utc_now_iso() if body.archived else None
    if updates:
        assignments = ", ".join(f"{name} = ?" for name in updates)
        db.execute(f"UPDATE sources SET {assignments} WHERE id = ?", (*updates.values(), source_id))
        db.commit()
    return _get(db, source_id)


@router.delete("/{source_id}", status_code=204, summary='"Delete" = archive (no articles are deleted)')
def archive_source(source_id: int, db: DB) -> Response:
    _get(db, source_id)
    db.execute(
        "UPDATE sources SET archived_at = COALESCE(archived_at, ?) WHERE id = ?", (utc_now_iso(), source_id)
    )
    db.commit()
    return Response(status_code=204)
