"""Routes d'exécution : lancer une actualisation (collecte, évaluation) en arrière-plan, la suivre, l'annuler."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import DB
from app.api.models import CollectRequest, CollectStarted, Health, RunOut
from app.db.migrate import current_version

router = APIRouter(prefix="/api", tags=["collecte"])


def _run(db: sqlite3.Connection, run_id: int) -> dict:
    row = db.execute("SELECT * FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "collecte introuvable")
    logs = db.execute(
        """SELECT l.source_id, s.name, l.status, l.http_status, l.new_articles, l.error, l.duration_ms
           FROM fetch_logs l JOIN sources s ON s.id = l.source_id WHERE l.run_id = ? ORDER BY l.id""",
        (run_id,),
    ).fetchall()
    return {
        "id": row["id"], "status": row["status"], "stage": row["stage"], "triggered_by": row["triggered_by"],
        "started_at": row["started_at"], "finished_at": row["finished_at"], "feeds_total": row["feeds_total"],
        "feeds_done": len(logs), "feeds_failed": sum(1 for log in logs if log["status"] == "error"),
        "articles_new": sum(log["new_articles"] for log in logs), "articles_to_evaluate": row["articles_to_evaluate"],
        "articles_evaluated": row["articles_evaluated"], "articles_relevant": row["articles_relevant"],
        "ollama_model": row["ollama_model"], "error": row["error"], "note": row["note"],
        "sources": [
            {"source_id": l["source_id"], "name": l["name"], "status": l["status"], "http_status": l["http_status"],
             "new_articles": l["new_articles"], "error": l["error"], "duration_ms": l["duration_ms"]}
            for l in logs
        ],
    }


@router.post("/runs/collect", response_model=CollectStarted, status_code=202, summary="Actualiser (collecte en arrière-plan)")
def start_collection(request: Request, body: CollectRequest | None = None) -> dict:
    """Démarre la collecte et rend la main immédiatement : suivez-la avec GET /api/runs/{run_id}.
    Une seule collecte à la fois (409 sinon, avec l'identifiant de celle en cours)."""
    run_id, started = request.app.state.collector.start(body.source_ids if body else None, evaluate=bool(body and body.evaluate))
    if not started:
        raise HTTPException(409, detail={"message": "une collecte est déjà en cours", "run_id": run_id})
    return {"run_id": run_id}


@router.get("/runs/latest", response_model=RunOut, summary="Dernière collecte")
def latest_run(db: DB) -> dict:
    row = db.execute("SELECT id FROM pipeline_runs ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        raise HTTPException(404, "aucune collecte pour l'instant")
    return _run(db, row["id"])


@router.get("/runs/{run_id}", response_model=RunOut, summary="État et résultat d'une collecte")
def get_run(run_id: int, db: DB) -> dict:
    return _run(db, run_id)


@router.get("/health", response_model=Health, summary="État de l'application")
def health(request: Request, db: DB) -> dict:
    return {
        "status": "ok",
        "schema_version": current_version(db),
        "collecting": request.app.state.collector.is_running(),
    }
