"""DAILY editorial selection (second filter) and frozen issue snapshots.

Principles:
  * Only considers effective ``daily = 1`` articles that represent their topic cluster.
  * No minimum quota: ``[daily] max_*`` settings are soft caps per section.
  * A topic already published in a previous DAILY issue does not return before ``daily_repeat_window_days``.
  * An issue is a frozen snapshot (``daily_issues`` + ``daily_issue_items``): later re-evaluation does not alter it.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.api.queries import SORT_KEY, sources_of
from app.core.timeutil import utc_now_iso
from app.selection.prefilter import freshness_since

SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("world", "World", "max_world"),
    ("physics_mathematics", "Physics & Mathematics", "max_physics_mathematics"),
    ("scientific_breakthroughs", "Scientific Breakthroughs", "max_scientific_breakthroughs"),
    ("something_different", "Something Different", "max_something_different"),
)
SECTION_LABELS: dict[str, str] = {key: label for key, label, _ in SECTIONS}


@dataclass(frozen=True)
class DailyCandidate:
    article_id: int
    title: str
    description: str | None
    url: str
    published_at: str | None
    first_seen_at: str
    author: str | None
    language: str | None
    sources: list[dict]
    category_key: str | None
    category_label: str | None
    section: str
    relevance_score: int | None
    importance_score: int | None
    reason_snapshot: str | None
    manual_daily: bool


@dataclass(frozen=True)
class DailySectionSelection:
    key: str
    label: str
    items: list[DailyCandidate]


@dataclass(frozen=True)
class DailySelection:
    issue_date: str
    sections: list[DailySectionSelection]

    @property
    def total_items(self) -> int:
        return sum(len(section.items) for section in self.sections)


def local_issue_date(now: datetime | None = None) -> str:
    """Local issue date (``YYYY-MM-DD``)."""
    moment = now.astimezone() if now is not None else datetime.now().astimezone()
    return moment.date().isoformat()


def _already_published(connection: sqlite3.Connection, issue_date_str: str, repeat_window_days: int) -> tuple[set[int], set[int]]:
    """Articles and topics (clusters) already published in a previous DAILY issue within the non-repeat window."""
    if repeat_window_days <= 0:
        return set(), set()
    since_day = (date.fromisoformat(issue_date_str) - timedelta(days=repeat_window_days)).isoformat()
    rows = connection.execute(
        """SELECT DISTINCT i.article_id, a.cluster_id
           FROM daily_issue_items i
           JOIN daily_issues d ON d.id = i.issue_id
           JOIN articles a ON a.id = i.article_id
           WHERE d.issue_date >= ? AND d.issue_date < ?""",
        (since_day, issue_date_str),
    ).fetchall()
    article_ids = {row["article_id"] for row in rows}
    cluster_ids = {row["cluster_id"] for row in rows if row["cluster_id"] is not None}
    return article_ids, cluster_ids


def select_daily_candidates(
    connection: sqlite3.Connection,
    settings: dict,
    *,
    issue_date: str | None = None,
    now: datetime | None = None,
) -> DailySelection:
    """Select articles for today's DAILY issue without writing to the database."""
    target_date = issue_date or local_issue_date(now)
    since = freshness_since(settings, now)
    repeat_days = settings["dedup"]["daily_repeat_window_days"]
    seen_articles, seen_clusters = _already_published(connection, target_date, repeat_days)

    rows = connection.execute(
        f"""SELECT a.id, a.title, a.description, a.canonical_url, a.published_at, a.first_seen_at,
                   a.author, a.language, a.cluster_id, {SORT_KEY} AS sort_key,
                   e.category_key, c.label AS category_label, c.daily_section,
                   e.relevance_score, e.importance_score, e.reason,
                   CASE WHEN o.daily = 1 THEN 1 ELSE 0 END AS manual_daily
            FROM articles a
            JOIN v_article_representative r ON r.article_id = a.id
            JOIN v_article_effective e ON e.article_id = a.id
            LEFT JOIN categories c ON c.key = e.category_key
            LEFT JOIN article_overrides o ON o.article_id = a.id
            WHERE e.daily = 1 AND (a.prefilter_status != 'rejected' OR e.has_override = 1) AND {SORT_KEY} >= ?
            ORDER BY manual_daily DESC,
                     COALESCE(e.importance_score, 0) DESC,
                     COALESCE(e.relevance_score, 0) DESC,
                     sort_key DESC,
                     a.id DESC""",
        (since,),
    ).fetchall()

    eligible = [
        row for row in rows
        if row["id"] not in seen_articles and (row["cluster_id"] is None or row["cluster_id"] not in seen_clusters)
    ]
    sources = sources_of(connection, [row["id"] for row in eligible])

    by_section: dict[str, list[DailyCandidate]] = {key: [] for key, _, _ in SECTIONS}
    daily_limits = settings["daily"]
    for row in eligible:
        section = row["daily_section"] or ("something_different" if row["manual_daily"] else None)
        if section not in by_section:
            continue
        reason = row["reason"] or ("Manually selected for DAILY." if row["manual_daily"] else None)
        by_section[section].append(
            DailyCandidate(
                article_id=row["id"],
                title=row["title"],
                description=row["description"],
                url=row["canonical_url"],
                published_at=row["published_at"],
                first_seen_at=row["first_seen_at"],
                author=row["author"],
                language=row["language"],
                sources=sources.get(row["id"], []),
                category_key=row["category_key"],
                category_label=row["category_label"],
                section=section,
                relevance_score=row["relevance_score"],
                importance_score=row["importance_score"],
                reason_snapshot=reason,
                manual_daily=bool(row["manual_daily"]),
            )
        )

    sections: list[DailySectionSelection] = []
    for key, label, limit_key in SECTIONS:
        cap = max(0, int(daily_limits.get(limit_key, 0)))
        picked = by_section[key][:cap]
        if picked:
            sections.append(DailySectionSelection(key=key, label=label, items=picked))
    return DailySelection(issue_date=target_date, sections=sections)


def create_issue_snapshot(
    connection: sqlite3.Connection,
    selection: DailySelection,
    *,
    run_id: int | None = None,
) -> int:
    """Store a frozen issue snapshot in the database (without writing HTML files) and return its ``issue_id``."""
    if selection.total_items == 0:
        raise ValueError("cannot create an empty DAILY issue")
    started_tx = not connection.in_transaction
    if started_tx:
        connection.execute("BEGIN IMMEDIATE")
    try:
        revision = (
            connection.execute(
                "SELECT COALESCE(MAX(revision), 0) + 1 FROM daily_issues WHERE issue_date = ?",
                (selection.issue_date,),
            ).fetchone()[0]
        )
        cursor = connection.execute(
            "INSERT INTO daily_issues (issue_date, revision, run_id, generated_at) VALUES (?, ?, ?, ?)",
            (selection.issue_date, revision, run_id, utc_now_iso()),
        )
        issue_id = cursor.lastrowid
        for section in selection.sections:
            for rank, item in enumerate(section.items, start=1):
                connection.execute(
                    """INSERT INTO daily_issue_items (issue_id, article_id, section, rank, reason_snapshot)
                       VALUES (?, ?, ?, ?, ?)""",
                    (issue_id, item.article_id, section.key, rank, item.reason_snapshot),
                )
        connection.commit()
        return issue_id
    except BaseException:
        if started_tx and connection.in_transaction:
            connection.rollback()
        raise
