"""Runs pipeline jobs in the background: collect, evaluate, or both in sequence. One at a time.

A run lasts from a few seconds to several minutes, so it never executes inside an HTTP request.
The worker thread opens its own SQLite connections (one connection per thread) and its own HTTP
client. The run ID is known immediately, before the thread starts.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable

import httpx

from app.ai.provider import LLMProvider
from app.core.timeutil import utc_now_iso
from app.db.connection import connect
from app.pipeline.collect import collect_all, create_run
from app.pipeline.lock import PipelineFileLock
from app.pipeline.runs import finish_run, set_stage
from app.selection.evaluate import build_context, run_evaluation

logger = logging.getLogger(__name__)


def fail_interrupted_runs(db_path: Path | str) -> int:
    """On startup: any run still marked 'running' was interrupted (app shutdown). Returns count."""
    file_lock = PipelineFileLock(db_path)
    if not file_lock.acquire():
        return 0
    try:
        connection = connect(db_path)
        try:
            cursor = connection.execute(
                "UPDATE pipeline_runs SET status = 'failed', finished_at = ?,"
                " error = 'interrupted: application stopped during run' WHERE status = 'running'",
                (utc_now_iso(),),
            )
            connection.commit()
            return cursor.rowcount
        finally:
            connection.close()
    finally:
        file_lock.release()


class PipelineManager:
    def __init__(
        self,
        db_path: Path | str,
        settings: dict,
        client_factory: Callable[[], httpx.Client],
        provider_factory: Callable[[], LLMProvider],
    ) -> None:
        self._db_path = db_path
        self._settings = settings
        self._client_factory = client_factory
        self._provider_factory = provider_factory
        self._lock = threading.Lock()
        self._file_lock = PipelineFileLock(db_path)
        self._thread: threading.Thread | None = None
        self._run_id: int | None = None
        self._cancel = threading.Event()

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def current_run_id(self) -> int | None:
        return self._run_id if self.is_running() else None

    def start(
        self, source_ids: list[int] | None = None, *, collect: bool = True, evaluate: bool = False, limit: int | None = None
    ) -> tuple[int | None, bool]:
        """Start a run. Returns ``(run_id, started)``; if a run is already active, returns its ID and ``False``."""
        if not (collect or evaluate):
            raise ValueError("a run must collect and/or evaluate")
        with self._lock:
            if self.is_running():
                return self._run_id, False
            if not self._file_lock.acquire():
                connection = connect(self._db_path)
                try:
                    row = connection.execute("SELECT id FROM pipeline_runs WHERE status = 'running' ORDER BY id DESC LIMIT 1").fetchone()
                    return (row["id"] if row else None), False
                finally:
                    connection.close()
            try:
                connection = connect(self._db_path)
                try:
                    run_id = create_run(connection, "manual", source_ids if collect else [])
                    if not collect:
                        set_stage(connection, run_id, "evaluate")
                finally:
                    connection.close()
                self._run_id = run_id
                self._cancel = threading.Event()
                self._thread = threading.Thread(
                    target=self._work, args=(run_id, source_ids, collect, evaluate, limit, self._cancel), name=f"pipeline-{run_id}", daemon=True
                )
                self._thread.start()
                return run_id, True
            except BaseException:
                self._file_lock.release()
                raise

    def cancel(self, run_id: int) -> bool:
        """Request cancellation of the active run (finishes current article). Returns False if not active."""
        with self._lock:
            if run_id == self._run_id and self.is_running():
                self._cancel.set()
                return True
            return False

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for the active run to finish (useful in tests). Returns True if finished."""
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return not self.is_running()

    def shutdown(self, timeout: float = 2.0) -> None:
        """Signal the active run to stop and wait briefly for its worker thread to exit."""
        with self._lock:
            self._cancel.set()
            thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)

    # ------------------------------------------------------------------ thread

    def _work(self, run_id: int, source_ids: list[int] | None, collect: bool, evaluate: bool, limit: int | None, cancel: threading.Event) -> None:
        connection = None
        try:
            connection = connect(self._db_path)
            if collect:
                client = self._client_factory()
                try:
                    report = collect_all(
                        connection, client, self._settings, run_id=run_id, source_ids=source_ids,
                        finalize=not evaluate, should_cancel=cancel.is_set,
                    )
                finally:
                    client.close()
                if not evaluate:
                    return
                if report.status == "cancelled":
                    finish_run(connection, run_id, "cancelled", note="collection cancelled")
                    return
                if report.status == "failed":
                    finish_run(connection, run_id, "failed", error="all sources failed")
                    return
                if cancel.is_set():
                    finish_run(connection, run_id, "cancelled", note="collection finished, evaluation cancelled")
                    return
            self._evaluate(connection, run_id, chained=collect, limit=limit, cancel=cancel)
        except Exception as error:  # unexpected bug: log it and fail the run instead of leaving it 'running'
            logger.exception("run %s interrupted by an error", run_id)
            if connection is not None:
                connection.rollback()
                row = connection.execute("SELECT status FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
                if row is not None and row["status"] == "running":
                    finish_run(connection, run_id, "failed", error=repr(error))
        finally:
            if connection is not None:
                connection.close()
            self._file_lock.release()

    def _evaluate(self, connection, run_id: int, chained: bool, limit: int | None, cancel: threading.Event) -> None:
        """Evaluation stage. After a successful collection, an evaluation issue is only a NOTE:
        collection succeeded and articles remain queued for next time. Only a standalone
        evaluation run can fail outright."""
        provider = self._provider_factory()
        status = provider.status()
        if not status.ready:
            reason = status.error or "model unavailable"
            if chained:
                finish_run(connection, run_id, "succeeded", note=f"evaluation skipped: {reason}")
            else:
                finish_run(connection, run_id, "failed", error=reason)
            return
        set_stage(connection, run_id, "evaluate")
        context = build_context(connection, self._settings, provider.model)
        outcome = run_evaluation(connection, provider, context, self._settings, run_id=run_id, should_cancel=cancel.is_set, limit=limit)

        if outcome.cancelled:
            finish_run(connection, run_id, "cancelled", note=f"{outcome.evaluated}/{outcome.to_evaluate} articles evaluated before cancellation")
        elif outcome.aborted:
            if chained:
                finish_run(connection, run_id, "succeeded", note=f"evaluation interrupted: {outcome.aborted}")
            else:
                finish_run(connection, run_id, "failed", error=outcome.aborted)
        else:
            note = f"{outcome.deferred} article(s) remain to evaluate (per-run limit reached)" if outcome.deferred else None
            finish_run(connection, run_id, "succeeded", note=note)


# Legacy alias (phase 3): collect-only remains a special case.
CollectionManager = PipelineManager
