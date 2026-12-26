"""FEED routes: article listing, filters, search, read state, and favorites."""
from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import DB
from app.api.models import (
    ArticleDetail, ArticlePage, ArticleState, ArticleStatePatch, Counts, MarkReadRequest, MarkReadResult,
)
from app.api.queries import (
    SORT_KEY, article_evaluation, favorites_count, hydrate_articles, sources_of, total_unread, unread_by_folder,
    unread_by_source,
)
from app.core.timeutil import ISO_FORMAT, utc_now_iso

router = APIRouter(prefix="/api", tags=["articles"])

_PERIODS = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
_ARTICLE_COLUMNS = (
    "a.id, a.title, a.description, a.canonical_url, a.published_at, a.first_seen_at, a.image_url, a.author,"
    " a.language, a.cluster_id, COALESCE(s.is_read, 0) AS is_read, COALESCE(s.is_favorite, 0) AS is_favorite"
)


_FTS_TOKEN = re.compile(r'(?:^|(?<=\s))(-?)"([^"]+)"|(?:^|(?<=\s))(-)(\w+)|(\w+)', re.UNICODE)


def fts_query(text: str) -> str | None:
    """Convert free-text input into a safe FTS5 query.

    Supports single words (last positive word matched as a prefix ``*``), exact quoted phrases
    (``"black hole"``), and exclusions (``-podcast``), while neutralizing raw FTS5 syntax.
    A leading ``-`` only triggers exclusion at the start of the query or after whitespace,
    so hyphenated terms like ``covid-19`` are kept as positive tokens.
    Returns None if the input contains no usable positive term.
    """
    positives: list[str] = []
    negatives: list[str] = []
    last_is_word = False

    for neg_q, phrase, neg_w, neg_word, pos_word in _FTS_TOKEN.findall(text):
        if len(positives) + len(negatives) >= 10:
            break
        if phrase:
            words = re.findall(r"\w+", phrase, re.UNICODE)
            if not words:
                continue
            expr = f'"{" ".join(words)}"'
            if neg_q == "-":
                negatives.append(expr)
            else:
                positives.append(expr)
                last_is_word = False
        elif neg_word:
            negatives.append(f'"{neg_word}"')
        elif pos_word:
            positives.append(f'"{pos_word}"')
            last_is_word = True

    if not positives:
        return None
    if last_is_word:
        positives[-1] += "*"
    if not negatives:
        return " ".join(positives)
    return " ".join(positives) + "".join(f" NOT {neg}" for neg in negatives)


def encode_cursor(sort_key: str, article_id: int) -> str:
    return base64.urlsafe_b64encode(json.dumps([sort_key, article_id]).encode()).decode()


def decode_cursor(cursor: str) -> tuple[str, int]:
    try:
        sort_key, article_id = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        if not isinstance(sort_key, str) or isinstance(article_id, bool) or not isinstance(article_id, int):
            raise ValueError
        return sort_key, article_id
    except (binascii.Error, ValueError, TypeError, json.JSONDecodeError) as error:
        raise HTTPException(422, "invalid cursor") from error


def to_iso(value: str) -> str:
    """Normalize an ISO-8601 timestamp (with/without time or timezone) to UTC "...Z"."""
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError as error:
        raise HTTPException(422, f"invalid date: {value!r}") from error
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime(ISO_FORMAT)


def _scope(source_id: int | None, folder_id: int | None) -> tuple[list[str], list]:
    clauses: list[str] = []
    params: list = []
    if source_id is not None:
        clauses.append("EXISTS (SELECT 1 FROM article_sources x WHERE x.article_id = a.id AND x.source_id = ?)")
        params.append(source_id)
    if folder_id is not None:
        clauses.append(
            "EXISTS (SELECT 1 FROM article_sources x JOIN sources src ON src.id = x.source_id"
            " WHERE x.article_id = a.id AND src.folder_id = ?)"
        )
        params.append(folder_id)
    return clauses, params


@router.get("/articles", response_model=ArticlePage, summary="List articles (FEED)")
def list_articles(
    db: DB,
    source_id: int | None = None,
    folder_id: int | None = None,
    unread: bool = False,
    favorites: bool = False,
    period: Literal["24h", "7d", "30d"] | None = None,
    category: str | None = Query(None, max_length=60, description="Effective category (AI or manual override)"),
    status: Literal["relevant", "daily"] | None = Query(None, description="Filter by AI selection (relevant or DAILY)"),
    q: str | None = Query(None, max_length=200, description="Full-text search (title, description)"),
    include_duplicates: bool = Query(False, description="Also show older articles on the same topic"),
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = Query(None, max_length=512),
) -> dict:
    """Newest first. Cursor pagination: pages never repeat or skip articles, even if new ones arrive in between."""
    clauses, params = _scope(source_id, folder_id)
    if not include_duplicates:
        clauses.append("a.id IN (SELECT article_id FROM v_article_representative)")
    if unread:
        clauses.append("COALESCE(s.is_read, 0) = 0")
    if favorites:
        clauses.append("COALESCE(s.is_favorite, 0) = 1")
    if category:
        clauses.append("a.id IN (SELECT article_id FROM v_article_effective WHERE category_key = ?)")
        params.append(category)
    if status == "relevant":
        clauses.append("a.id IN (SELECT article_id FROM v_article_effective WHERE relevant = 1)")
    elif status == "daily":
        clauses.append("a.id IN (SELECT article_id FROM v_article_effective WHERE daily = 1)")
    if period:
        since = (datetime.now(timezone.utc) - _PERIODS[period]).strftime(ISO_FORMAT)
        clauses.append(f"{SORT_KEY} >= ?")
        params.append(since)
    if q is not None and q.strip():
        match = fts_query(q)
        if match is None:
            return {"items": [], "next_cursor": None}
        clauses.append("a.id IN (SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?)")
        params.append(match)
    if cursor:
        last_key, last_id = decode_cursor(cursor)
        clauses.append(f"({SORT_KEY}, a.id) < (?, ?)")
        params += [last_key, last_id]

    where = " AND ".join(clauses) or "1"
    rows = db.execute(
        f"SELECT {_ARTICLE_COLUMNS}, {SORT_KEY} AS sort_key FROM articles a"
        f" LEFT JOIN article_state s ON s.article_id = a.id WHERE {where}"
        f" ORDER BY sort_key DESC, a.id DESC LIMIT ?",
        (*params, limit + 1),
    ).fetchall()
    page, has_more = rows[:limit], len(rows) > limit
    next_cursor = encode_cursor(page[-1]["sort_key"], page[-1]["id"]) if has_more else None
    return {"items": hydrate_articles(db, page), "next_cursor": next_cursor}


@router.post("/articles/mark-read", response_model=MarkReadResult, summary="Mark all as read")
def mark_read(body: MarkReadRequest, db: DB) -> dict:
    """Marks ALL articles in the scope as read (including hidden duplicates so they do not reappear unread).
    A scope is required; pass ``all: true`` to mark everything."""
    clauses, params = _scope(body.source_id, body.folder_id)
    if body.older_than:
        clauses.append(f"{SORT_KEY} < ?")
        params.append(to_iso(body.older_than))
    where = " AND ".join(clauses) or "1"
    cursor = db.execute(
        f"INSERT INTO article_state (article_id, is_read, read_at) SELECT a.id, 1, ? FROM articles a WHERE {where}"
        " ON CONFLICT(article_id) DO UPDATE SET is_read = 1, read_at = COALESCE(read_at, excluded.read_at)"
        " WHERE is_read = 0",
        (utc_now_iso(), *params),
    )
    db.commit()
    return {"updated": cursor.rowcount}


@router.get("/articles/{article_id}", response_model=ArticleDetail, summary="Single article with topic duplicates")
def get_article(article_id: int, db: DB) -> dict:
    row = db.execute(
        f"SELECT {_ARTICLE_COLUMNS} FROM articles a LEFT JOIN article_state s ON s.article_id = a.id WHERE a.id = ?",
        (article_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "article not found")
    article = hydrate_articles(db, [row])[0]
    duplicates = []
    if row["cluster_id"] is not None:
        others = db.execute(
            f"SELECT a.id, a.title, a.canonical_url, a.published_at FROM articles a"
            f" WHERE a.cluster_id = ? AND a.id != ? ORDER BY {SORT_KEY} DESC, a.id DESC",
            (row["cluster_id"], article_id),
        ).fetchall()
        sources = sources_of(db, [other["id"] for other in others])
        duplicates = [
            {"id": o["id"], "title": o["title"], "url": o["canonical_url"], "published_at": o["published_at"],
             "sources": sources[o["id"]]}
            for o in others
        ]
    return {**article, "duplicates": duplicates, "evaluation": article_evaluation(db, article_id)}


@router.patch("/articles/{article_id}/state", response_model=ArticleState, summary="Read / unread, favorite")
def patch_state(article_id: int, body: ArticleStatePatch, db: DB) -> dict:
    if db.execute("SELECT 1 FROM articles WHERE id = ?", (article_id,)).fetchone() is None:
        raise HTTPException(404, "article not found")
    current = db.execute("SELECT * FROM article_state WHERE article_id = ?", (article_id,)).fetchone()
    was_read, was_favorite = (bool(current["is_read"]), bool(current["is_favorite"])) if current else (False, False)
    read_at = current["read_at"] if current else None
    favorited_at = current["favorited_at"] if current else None

    is_read = was_read if body.is_read is None else body.is_read
    is_favorite = was_favorite if body.is_favorite is None else body.is_favorite
    now = utc_now_iso()
    read_at = (read_at or now) if is_read else None
    favorited_at = (favorited_at or now) if is_favorite else None

    db.execute(
        "INSERT INTO article_state (article_id, is_read, read_at, is_favorite, favorited_at) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(article_id) DO UPDATE SET is_read = excluded.is_read, read_at = excluded.read_at,"
        " is_favorite = excluded.is_favorite, favorited_at = excluded.favorited_at",
        (article_id, int(is_read), read_at, int(is_favorite), favorited_at),
    )
    db.commit()
    return {"is_read": is_read, "is_favorite": is_favorite}


@router.get("/counts", response_model=Counts, summary="Unread counters (sidebar)")
def counts(db: DB) -> dict:
    """Unread counts among default visible articles (duplicates hidden), plus favorites count."""
    return {
        "total_unread": total_unread(db),
        "favorites": favorites_count(db),
        "sources": unread_by_source(db),
        "folders": unread_by_folder(db),
    }
