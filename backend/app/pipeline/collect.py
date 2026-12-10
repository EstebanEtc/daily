"""Orchestration de la collecte : parcourt les sources actives, journalise chaque résultat."""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from typing import Callable

import httpx

from app.collector.fetch import fetch_feed
from app.collector.parse import FeedParseError, parse_feed
from app.collector.store import StoreStats, store_articles
from app.core.timeutil import utc_now_iso


@dataclass
class SourceReport:
    source_id: int
    name: str
    status: str                      # "ok" | "not_modified" | "error"
    http_status: int | None = None
    entries: int = 0                 # entrées lues dans le flux
    stats: StoreStats = field(default_factory=StoreStats)
    message: str | None = None       # erreur, ou avertissement si status == "ok"
    duration_ms: int = 0


@dataclass
class CollectReport:
    run_id: int
    status: str                      # "succeeded" | "failed"
    sources: list[SourceReport]

    @property
    def feeds_failed(self) -> int:
        return sum(1 for report in self.sources if report.status == "error")

    @property
    def articles_new(self) -> int:
        return sum(report.stats.created for report in self.sources)


def _collect_source(
    connection: sqlite3.Connection,
    client: httpx.Client,
    source: sqlite3.Row,
    settings: dict,
    run_id: int,
    sleep: Callable[[float], None],
) -> SourceReport:
    collector = settings["collector"]
    result = fetch_feed(
        client,
        source["feed_url"],
        etag=source["etag"],
        last_modified=source["last_modified"],
        max_retries=collector["max_retries"],
        backoff_seconds=collector["retry_backoff_seconds"],
        sleep=sleep,
        allow_private_urls=bool(collector.get("allow_private_urls", False)),
    )
    report = SourceReport(
        source_id=source["id"], name=source["name"], status=result.status,
        http_status=result.http_status, message=result.error, duration_ms=result.duration_ms,
    )

    if result.status == "ok":
        try:
            parsed = parse_feed(result.content, source["language"], collector["max_articles_per_feed"])
            report.entries = len(parsed.articles) + sum(parsed.skipped.values())
            report.stats = store_articles(connection, source["id"], parsed.articles, settings["dedup"])
            connection.commit()
            notes = [parsed.warning] if parsed.warning else []
            if parsed.skipped:
                detail = ", ".join(f"{count} {reason}" for reason, count in parsed.skipped.items())
                notes.append(f"entrées ignorées : {detail}")
            report.message = "; ".join(notes) or None
        except FeedParseError as error:
            report.status, report.message = "error", str(error)
        except sqlite3.Error as error:
            connection.rollback()
            report.status, report.message = "error", f"erreur base de données : {error}"
            report.stats = StoreStats()

    # État de la source. ETag/Last-Modified ne sont mémorisés que si le flux a été entièrement
    # traité : sinon, le prochain passage recevrait un 304 et l'on raterait des articles.
    if report.status == "error":
        connection.execute(
            "UPDATE sources SET last_fetched_at = ?, last_status = 'error',"
            " consecutive_failures = consecutive_failures + 1 WHERE id = ?",
            (utc_now_iso(), source["id"]),
        )
    elif report.status == "ok":
        connection.execute(
            "UPDATE sources SET last_fetched_at = ?, last_status = 'ok', consecutive_failures = 0,"
            " etag = ?, last_modified = ? WHERE id = ?",
            (utc_now_iso(), result.etag, result.last_modified, source["id"]),
        )
    else:  # not_modified
        connection.execute(
            "UPDATE sources SET last_fetched_at = ?, last_status = 'not_modified',"
            " consecutive_failures = 0 WHERE id = ?",
            (utc_now_iso(), source["id"]),
        )
    connection.execute(
        "INSERT INTO fetch_logs (run_id, source_id, status, http_status, new_articles, error, duration_ms)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            run_id, source["id"], report.status, report.http_status,
            report.stats.created, report.message, report.duration_ms,
        ),
    )
    connection.commit()
    return report


def select_sources(connection: sqlite3.Connection, source_ids: list[int] | None = None) -> list[sqlite3.Row]:
    """Sources à collecter : actives et non archivées, éventuellement limitées à ``source_ids``."""
    sources = connection.execute(
        "SELECT * FROM sources WHERE is_active = 1 AND archived_at IS NULL ORDER BY id"
    ).fetchall()
    if source_ids is not None:
        wanted = set(source_ids)
        sources = [source for source in sources if source["id"] in wanted]
    return sources


def create_run(connection: sqlite3.Connection, triggered_by: str = "manual", source_ids: list[int] | None = None) -> int:
    """Crée la ligne ``pipeline_runs`` d'une collecte (permet de connaître l'identifiant avant de démarrer)."""
    run_id = connection.execute(
        "INSERT INTO pipeline_runs (triggered_by, stage, feeds_total) VALUES (?, 'collect', ?)",
        (triggered_by, len(select_sources(connection, source_ids))),
    ).lastrowid
    connection.commit()
    return run_id


def collect_all(
    connection: sqlite3.Connection,
    client: httpx.Client,
    settings: dict,
    triggered_by: str = "manual",
    sleep: Callable[[float], None] = time.sleep,
    run_id: int | None = None,
    source_ids: list[int] | None = None,
    finalize: bool = True,
) -> CollectReport:
    """Collecte les sources actives (non archivées) et enregistre le run dans ``pipeline_runs``.

    Chaque source est isolée : l'échec de l'une n'empêche pas les autres. Le run est « failed »
    uniquement si TOUTES les sources ont échoué. ``run_id`` : run déjà créé par ``create_run`` (sinon créé ici) ;
    ``source_ids`` : limite la collecte à ces sources. ``finalize=False`` : n'écrit pas le statut final (une
    évaluation suit dans la même exécution et c'est l'appelant qui la clôt).
    """
    sources = select_sources(connection, source_ids)
    if run_id is None:
        run_id = create_run(connection, triggered_by, source_ids)

    reports: list[SourceReport] = []
    try:
        for source in sources:
            reports.append(_collect_source(connection, client, source, settings, run_id, sleep))
    except Exception as error:  # bug inattendu : on garde une trace dans le run avant de remonter l'erreur
        connection.rollback()
        connection.execute(
            "UPDATE pipeline_runs SET status = 'failed', finished_at = ?, error = ? WHERE id = ?",
            (utc_now_iso(), repr(error), run_id),
        )
        connection.commit()
        raise

    summary = CollectReport(run_id=run_id, status="succeeded", sources=reports)
    if reports and summary.feeds_failed == len(reports):
        summary.status = "failed"
    if finalize:
        connection.execute(
            "UPDATE pipeline_runs SET status = ?, stage = 'done', finished_at = ?, feeds_failed = ?,"
            " articles_new = ?, error = ? WHERE id = ?",
            (
                summary.status, utc_now_iso(), summary.feeds_failed, summary.articles_new,
                "toutes les sources ont échoué" if summary.status == "failed" else None, run_id,
            ),
        )
    else:
        connection.execute(
            "UPDATE pipeline_runs SET feeds_failed = ?, articles_new = ? WHERE id = ?",
            (summary.feeds_failed, summary.articles_new, run_id),
        )
    connection.commit()
    return summary
