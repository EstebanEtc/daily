"""Lance les exécutions en arrière-plan : collecte, évaluation, ou les deux à la suite. Une seule à la fois.

Une exécution dure de quelques secondes à plusieurs minutes : elle ne s'exécute jamais DANS une requête HTTP. Le thread
ouvre ses propres connexions (SQLite : une connexion par thread) et son propre client HTTP. Le numéro de l'exécution est
connu immédiatement, avant le démarrage du thread.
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
    """Au démarrage : tout run encore « running » a été interrompu (arrêt de l'application). Retourne leur nombre."""
    connection = connect(db_path)
    try:
        cursor = connection.execute(
            "UPDATE pipeline_runs SET status = 'failed', finished_at = ?,"
            " error = 'interrompu : application arrêtée pendant l''exécution' WHERE status = 'running'",
            (utc_now_iso(),),
        )
        connection.commit()
        return cursor.rowcount
    finally:
        connection.close()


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
    ) -> tuple[int, bool]:
        """Démarre une exécution. Retourne ``(run_id, démarrée)`` ; si une exécution est déjà en cours, retourne son
        identifiant et ``False``."""
        if not (collect or evaluate):
            raise ValueError("une exécution doit collecter et/ou évaluer")
        with self._lock:
            if self.is_running():
                return self._run_id, False
            if not self._file_lock.acquire():
                connection = connect(self._db_path)
                try:
                    row = connection.execute("SELECT id FROM pipeline_runs WHERE status = 'running' ORDER BY id DESC LIMIT 1").fetchone()
                    return (row["id"] if row else 0), False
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
        """Demande l'arrêt de l'exécution en cours (l'article en cours est terminé). False si ce n'est pas elle."""
        with self._lock:
            if run_id == self._run_id and self.is_running():
                self._cancel.set()
                return True
            return False

    def wait(self, timeout: float | None = None) -> bool:
        """Attend la fin de l'exécution en cours (utile aux tests). Retourne True si terminée."""
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return not self.is_running()

    # ------------------------------------------------------------------ thread

    def _work(self, run_id: int, source_ids: list[int] | None, collect: bool, evaluate: bool, limit: int | None, cancel: threading.Event) -> None:
        connection = connect(self._db_path)
        try:
            if collect:
                client = self._client_factory()
                try:
                    report = collect_all(connection, client, self._settings, run_id=run_id, source_ids=source_ids, finalize=not evaluate)
                finally:
                    client.close()
                if not evaluate:
                    return
                if report.status == "failed":
                    finish_run(connection, run_id, "failed", error="toutes les sources ont échoué")
                    return
                if cancel.is_set():
                    finish_run(connection, run_id, "cancelled", note="collecte terminée, évaluation annulée")
                    return
            self._evaluate(connection, run_id, chained=collect, limit=limit, cancel=cancel)
        except Exception as error:  # bug inattendu : trace dans le journal et dans l'exécution, sans laisser « running »
            logger.exception("exécution %s interrompue par une erreur", run_id)
            connection.rollback()
            row = connection.execute("SELECT status FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
            if row is not None and row["status"] == "running":
                finish_run(connection, run_id, "failed", error=repr(error))
        finally:
            connection.close()
            self._file_lock.release()

    def _evaluate(self, connection, run_id: int, chained: bool, limit: int | None, cancel: threading.Event) -> None:
        """Étape d'évaluation. Après une collecte réussie, un problème d'évaluation n'est qu'une REMARQUE : la collecte a
        réussi et les articles restent « à évaluer » pour la prochaine fois. Seule une évaluation seule peut « échouer »."""
        provider = self._provider_factory()
        status = provider.status()
        if not status.ready:
            reason = status.error or "modèle indisponible"
            if chained:
                finish_run(connection, run_id, "succeeded", note=f"évaluation ignorée : {reason}")
            else:
                finish_run(connection, run_id, "failed", error=reason)
            return
        set_stage(connection, run_id, "evaluate")
        context = build_context(connection, self._settings, provider.model)
        outcome = run_evaluation(connection, provider, context, self._settings, run_id=run_id, should_cancel=cancel.is_set, limit=limit)

        if outcome.cancelled:
            finish_run(connection, run_id, "cancelled", note=f"{outcome.evaluated}/{outcome.to_evaluate} articles évalués avant l'annulation")
        elif outcome.aborted:
            if chained:
                finish_run(connection, run_id, "succeeded", note=f"évaluation interrompue : {outcome.aborted}")
            else:
                finish_run(connection, run_id, "failed", error=outcome.aborted)
        else:
            note = f"{outcome.deferred} article(s) restent à évaluer (plafond par passage atteint)" if outcome.deferred else None
            finish_run(connection, run_id, "succeeded", note=note)


# Nom historique (phase 3) : la collecte seule reste un cas particulier.
CollectionManager = PipelineManager
