"""Full daily job: RSS collection -> Ollama evaluation -> DAILY generation -> iCloud export."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx

from app.ai.provider import LLMProvider, OllamaProvider
from app.collector.fetch import make_client
from app.core.config import load_categories, resolve_path
from app.db.connection import connect
from app.db.migrate import migrate
from app.db.seed import sync_categories
from app.export.icloud import export_issue_to_icloud
from app.journal.archive import generate_daily_issue
from app.pipeline.collect import collect_all, create_run
from app.pipeline.runs import finish_run, set_stage
from app.selection.evaluate import build_context, run_evaluation
from app.selection.thresholds import apply_thresholds, thresholds_from


@dataclass(frozen=True)
class DailyJobReport:
    run_id: int
    collect_status: str
    articles_new: int
    articles_evaluated: int
    articles_relevant: int
    issue_id: int | None
    issue_date: str | None
    exported_path: str | None
    note: str | None


def run_daily_job(
    settings: dict,
    *,
    db_path: Path | None = None,
    archive_dir: Path | None = None,
    client: httpx.Client | None = None,
    provider: LLMProvider | None = None,
    evaluate: bool = True,
    generate: bool = True,
    now: datetime | None = None,
) -> DailyJobReport:
    """Run the full pipeline without failing if Ollama or iCloud are unavailable."""
    target_db = db_path or resolve_path(settings["paths"]["database"])
    connection = connect(target_db)
    notes: list[str] = []
    own_client = client is None
    if own_client:
        client = make_client(settings["collector"])
    own_provider = provider is None
    if own_provider:
        provider = OllamaProvider(settings["ollama"])

    try:
        migrate(connection)
        sync_categories(connection, load_categories())
        apply_thresholds(connection, *thresholds_from(settings))

        run_id = create_run(connection, "scheduled", None)
        try:
            report = collect_all(connection, client, settings, run_id=run_id, finalize=False)

            evaluated = 0
            relevant = 0
            if report.status == "failed":
                finish_run(connection, run_id, "failed", error="all sources failed")
                return DailyJobReport(
                    run_id=run_id,
                    collect_status="failed",
                    articles_new=report.articles_new,
                    articles_evaluated=0,
                    articles_relevant=0,
                    issue_id=None,
                    issue_date=None,
                    exported_path=None,
                    note="all sources failed",
                )

            if evaluate:
                status = provider.status()
                if not status.ready:
                    notes.append(f"evaluation skipped: {status.error or 'model unavailable'}")
                else:
                    set_stage(connection, run_id, "evaluate")
                    context = build_context(connection, settings, provider.model)
                    outcome = run_evaluation(connection, provider, context, settings, run_id=run_id)
                    evaluated = outcome.evaluated
                    relevant = outcome.relevant
                    if outcome.aborted:
                        notes.append(f"evaluation interrupted: {outcome.aborted}")

            issue = None
            exported_path = None
            if generate:
                issue = generate_daily_issue(connection, settings, now=now, run_id=run_id, archive_dir=archive_dir)
                if issue is not None:
                    export_res = export_issue_to_icloud(connection, issue["id"], settings, archive_dir=archive_dir)
                    exported_path = export_res.exported_path
                    if export_res.configured and export_res.error:
                        notes.append(f"iCloud export failed: {export_res.error}")

            note = " · ".join(notes) if notes else None
            finish_run(connection, run_id, "succeeded", note=note)
            return DailyJobReport(
                run_id=run_id,
                collect_status=report.status,
                articles_new=report.articles_new,
                articles_evaluated=evaluated,
                articles_relevant=relevant,
                issue_id=issue["id"] if issue else None,
                issue_date=issue["issue_date"] if issue else None,
                exported_path=exported_path,
                note=note,
            )
        except Exception as error:
            connection.rollback()
            row = connection.execute("SELECT status FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
            if row is not None and row["status"] == "running":
                finish_run(connection, run_id, "failed", error=repr(error))
            raise
    finally:
        if own_client:
            client.close()
        if own_provider and hasattr(provider, "close"):
            provider.close()
        connection.close()
