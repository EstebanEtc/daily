"""Read DAILY issues from the database and write HTML briefings to the archive directory."""
from __future__ import annotations

import os
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from app.api.queries import sources_of
from app.core.config import resolve_path
from app.journal.render import render_archive_index_html, render_issue_html
from app.selection.daily import SECTION_LABELS, SECTIONS, create_issue_snapshot, select_daily_candidates


def issue_filename(issue_date: str, revision: int) -> str:
    return f"{issue_date}.html" if revision <= 1 else f"{issue_date}-r{revision}.html"


def list_issues(connection: sqlite3.Connection, limit: int = 60) -> list[dict]:
    rows = connection.execute(
        """SELECT d.id, d.issue_date, d.revision, d.html_path, d.exported_path, d.generated_at,
                  COUNT(i.article_id) AS item_count
           FROM daily_issues d
           LEFT JOIN daily_issue_items i ON i.issue_id = d.id
           GROUP BY d.id
           ORDER BY d.issue_date DESC, d.revision DESC
           LIMIT ?""",
        (limit,),
    ).fetchall()
    return [
        {
            "id": row["id"],
            "issue_date": row["issue_date"],
            "revision": row["revision"],
            "generated_at": row["generated_at"],
            "item_count": row["item_count"],
            "has_html": bool(row["html_path"]),
            "html_path": row["html_path"],
            "exported_path": row["exported_path"],
        }
        for row in rows
    ]


def load_issue(connection: sqlite3.Connection, issue_id: int) -> dict | None:
    """Load a full frozen issue (with the current read/favorite state of each article)."""
    issue = connection.execute(
        "SELECT id, issue_date, revision, html_path, exported_path, generated_at FROM daily_issues WHERE id = ?",
        (issue_id,),
    ).fetchone()
    if issue is None:
        return None

    rows = connection.execute(
        """SELECT i.section, i.rank, i.reason_snapshot,
                  a.id AS article_id, a.title, a.description, a.canonical_url, a.published_at,
                  a.first_seen_at, a.author, a.language,
                  COALESCE(s.is_read, 0) AS is_read, COALESCE(s.is_favorite, 0) AS is_favorite,
                  v.category_key, c.label AS category_label
           FROM daily_issue_items i
           JOIN articles a ON a.id = i.article_id
           LEFT JOIN article_state s ON s.article_id = a.id
           LEFT JOIN v_article_effective v ON v.article_id = a.id
           LEFT JOIN categories c ON c.key = v.category_key
           WHERE i.issue_id = ?
           ORDER BY i.rank, a.id""",
        (issue_id,),
    ).fetchall()

    sources = sources_of(connection, [row["article_id"] for row in rows])
    by_section: dict[str, list[dict]] = {key: [] for key, _, _ in SECTIONS}
    for row in rows:
        section_key = row["section"]
        if section_key not in by_section:
            continue
        by_section[section_key].append(
            {
                "id": row["article_id"],
                "title": row["title"],
                "description": row["description"],
                "url": row["canonical_url"],
                "published_at": row["published_at"],
                "first_seen_at": row["first_seen_at"],
                "author": row["author"],
                "language": row["language"],
                "sources": sources.get(row["article_id"], []),
                "is_read": bool(row["is_read"]),
                "is_favorite": bool(row["is_favorite"]),
                "section": section_key,
                "rank": row["rank"],
                "reason_snapshot": row["reason_snapshot"],
                "category_key": row["category_key"],
                "category_label": row["category_label"],
            }
        )

    sections = [
        {"key": key, "label": SECTION_LABELS[key], "items": by_section[key]}
        for key, _, _ in SECTIONS
        if by_section[key]
    ]
    return {
        "id": issue["id"],
        "issue_date": issue["issue_date"],
        "revision": issue["revision"],
        "generated_at": issue["generated_at"],
        "has_html": bool(issue["html_path"]),
        "html_path": issue["html_path"],
        "exported_path": issue["exported_path"],
        "sections": sections,
    }


def _atomic_write_text(path: Path, text: str) -> None:
    """Write UTF-8 text atomically via a temporary file in the target directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def write_issue_archive(connection: sqlite3.Connection, issue_id: int, archive_dir: Path) -> Path:
    """Write the standalone HTML for an issue and update ``index.html`` in ``archive_dir``."""
    issue = load_issue(connection, issue_id)
    if issue is None:
        raise ValueError(f"issue {issue_id} not found")
    archive_dir.mkdir(parents=True, exist_ok=True)
    filename = issue_filename(issue["issue_date"], issue["revision"])
    target = archive_dir / filename
    _atomic_write_text(target, render_issue_html(issue))

    connection.execute("UPDATE daily_issues SET html_path = ? WHERE id = ?", (filename, issue_id))
    connection.commit()

    index_path = archive_dir / "index.html"
    _atomic_write_text(index_path, render_archive_index_html(list_issues(connection, limit=2000)))
    return target


def generate_daily_issue(
    connection: sqlite3.Connection,
    settings: dict,
    *,
    issue_date: str | None = None,
    now: datetime | None = None,
    run_id: int | None = None,
    archive_dir: Path | None = None,
) -> dict | None:
    """Select, freeze in DB, and generate the HTML briefing for the day. Returns ``None`` if no articles are selected."""
    selection = select_daily_candidates(connection, settings, issue_date=issue_date, now=now)
    if selection.total_items == 0:
        return None
    issue_id = create_issue_snapshot(connection, selection, run_id=run_id)
    target_dir = archive_dir or resolve_path(settings["paths"]["archive_dir"])
    try:
        write_issue_archive(connection, issue_id, target_dir)
    except OSError:
        connection.execute("DELETE FROM daily_issue_items WHERE issue_id = ?", (issue_id,))
        connection.execute("DELETE FROM daily_issues WHERE id = ?", (issue_id,))
        connection.commit()
        raise
    return load_issue(connection, issue_id)
