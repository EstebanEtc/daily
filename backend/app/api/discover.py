"""Routes DISCOVER : les articles jugés pertinents (par l'IA, ou par vous), classés par thème et par jour de sélection."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from app.api.articles import _PERIODS, decode_cursor, encode_cursor, fts_query
from app.api.deps import DB
from app.api.models import CategoryCount, DiscoverDay, DiscoverPage
from app.api.queries import SORT_KEY, hydrate_articles
from app.core.timeutil import ISO_FORMAT

router = APIRouter(prefix="/api/discover", tags=["discover"])

# Articles pertinents (effectif : décision manuelle > IA), représentants de leur sujet (pas de doublons).
_BASE = """FROM articles a
JOIN v_article_effective e ON e.article_id = a.id
LEFT JOIN categories c ON c.key = e.category_key
WHERE e.relevant = 1 AND a.id IN (SELECT article_id FROM v_article_representative)"""
# Date de sélection : décision manuelle si elle existe, sinon évaluation de l'IA.
_SELECTED = "COALESCE(CASE WHEN e.has_override = 1 THEN e.override_updated_at END, e.evaluated_at)"
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _filters(
    source_id: int | None, period: str | None, unread: bool, favorites: bool, q: str | None
) -> tuple[list[str], list]:
    clauses: list[str] = []
    params: list = []
    if source_id is not None:
        clauses.append("EXISTS (SELECT 1 FROM article_sources x WHERE x.article_id = a.id AND x.source_id = ?)")
        params.append(source_id)
    if period:
        clauses.append(f"{SORT_KEY} >= ?")
        params.append((datetime.now(timezone.utc) - _PERIODS[period]).strftime(ISO_FORMAT))
    if unread:
        clauses.append("e.is_read = 0")
    if favorites:
        clauses.append("e.is_favorite = 1")
    if q is not None and q.strip():
        match = fts_query(q)
        clauses.append("a.id IN (SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?)" if match else "0")
        if match:
            params.append(match)
    return clauses, params


@router.get("", response_model=DiscoverPage, summary="Articles pertinents (DISCOVER)")
def list_discover(
    db: DB,
    category: str | None = Query(None, max_length=60, description="Catégorie effective ; « none » = sans catégorie"),
    source_id: int | None = None,
    period: Literal["24h", "7d", "30d"] | None = None,
    selected_on: str | None = Query(None, description="Jour de sélection AAAA-MM-JJ (historique)"),
    q: str | None = Query(None, max_length=200),
    unread: bool = False,
    favorites: bool = False,
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
) -> dict:
    """Du plus récent au plus ancien, pagination par curseur (comme FEED). Les doublons de sujet sont exclus."""
    clauses, params = _filters(source_id, period, unread, favorites, q)
    if category:
        clauses.append("e.category_key IS NULL" if category == "none" else "e.category_key = ?")
        if category != "none":
            params.append(category)
    if selected_on:
        if not _DAY.match(selected_on):
            raise HTTPException(422, "selected_on doit être au format AAAA-MM-JJ")
        clauses.append(f"substr({_SELECTED}, 1, 10) = ?")
        params.append(selected_on)
    if cursor:
        last_key, last_id = decode_cursor(cursor)
        clauses.append(f"({SORT_KEY}, a.id) < (?, ?)")
        params += [last_key, last_id]

    where = "".join(f" AND {clause}" for clause in clauses)
    rows = db.execute(
        f"""SELECT a.id AS id, a.title, a.description, a.canonical_url, a.published_at, a.first_seen_at, a.image_url,
                   a.author, a.language, a.cluster_id, e.is_read, e.is_favorite, {SORT_KEY} AS sort_key,
                   e.category_key, c.label AS category_label, c.daily_section, e.relevance_score, e.importance_score,
                   e.reason, {_SELECTED} AS selected_at, e.has_override
            {_BASE}{where} ORDER BY sort_key DESC, a.id DESC LIMIT ?""",
        (*params, limit + 1),
    ).fetchall()
    page, has_more = rows[:limit], len(rows) > limit

    extras = {row["id"]: row for row in page}
    items = [
        {**item, "category_key": extras[item["id"]]["category_key"], "category_label": extras[item["id"]]["category_label"],
         "daily_section": extras[item["id"]]["daily_section"], "relevance_score": extras[item["id"]]["relevance_score"],
         "importance_score": extras[item["id"]]["importance_score"], "reason": extras[item["id"]]["reason"],
         "selected_at": extras[item["id"]]["selected_at"], "has_override": bool(extras[item["id"]]["has_override"])}
        for item in hydrate_articles(db, page)
    ]
    return {"items": items, "next_cursor": encode_cursor(page[-1]["sort_key"], page[-1]["id"]) if has_more else None}


@router.get("/categories", response_model=list[CategoryCount], summary="Nombre d'articles par thème")
def list_categories(
    db: DB, source_id: int | None = None, period: Literal["24h", "7d", "30d"] | None = None,
    unread: bool = False, favorites: bool = False,
) -> list[dict]:
    clauses, params = _filters(source_id, period, unread, favorites, None)
    where = "".join(f" AND {clause}" for clause in clauses)
    rows = db.execute(
        f"""SELECT e.category_key AS key, c.label, c.daily_section, c.position, COUNT(*) AS count
            {_BASE}{where} GROUP BY e.category_key ORDER BY c.position IS NULL, c.position""",
        params,
    ).fetchall()
    return [{"key": row["key"], "label": row["label"] or "Sans catégorie", "daily_section": row["daily_section"], "count": row["count"]} for row in rows]


@router.get("/days", response_model=list[DiscoverDay], summary="Historique : articles sélectionnés par jour")
def list_days(db: DB, limit: int = Query(30, ge=1, le=365)) -> list[dict]:
    rows = db.execute(
        f"""SELECT substr({_SELECTED}, 1, 10) AS day, COUNT(*) AS count {_BASE}
            GROUP BY day HAVING day IS NOT NULL ORDER BY day DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    return [{"day": row["day"], "count": row["count"]} for row in rows]
