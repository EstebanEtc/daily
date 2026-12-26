"""RSS source routes: list, preview before adding, create, update, archive."""
from __future__ import annotations

import sqlite3
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from app.api.deps import DB
from app.api.models import PreviewOut, PreviewRequest, SourceCreate, SourceOut, SourcePatch
from app.api.queries import unread_by_source
from app.collector.discover import discover_feed_urls
from app.collector.fetch import fetch_feed, is_public_url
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
    existing = db.execute("SELECT id, archived_at FROM sources WHERE feed_url = ?", (feed_url,)).fetchone()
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
    try:
        source_id = db.execute(
            "INSERT INTO sources (name, feed_url, site_url, language, folder_id) VALUES (?, ?, ?, ?, ?)",
            (body.name, body.feed_url, body.site_url, body.language, body.folder_id),
        ).lastrowid
    except sqlite3.IntegrityError as error:
        existing = db.execute("SELECT id, archived_at FROM sources WHERE feed_url = ?", (body.feed_url,)).fetchone()
        raise HTTPException(
            409,
            detail={
                "message": "this source already exists" + (" (archived: restore it)" if existing["archived_at"] else ""),
                "existing_source_id": existing["id"],
                "archived": existing["archived_at"] is not None,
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
