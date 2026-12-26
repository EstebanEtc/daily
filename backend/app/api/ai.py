"""AI routes: Ollama status, background evaluation, manual overrides, single-article re-evaluation."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response

from app.api.deps import DB
from app.api.models import AiStatus, ArticleEvaluation, CategoryOut, CollectStarted, EvaluateRequest, OverridePut
from app.api.queries import article_evaluation
from app.core.timeutil import utc_now_iso
from app.selection.evaluate import build_context, evaluate_now, fetch_article, scan_articles
from app.selection.thresholds import thresholds_from

router = APIRouter(prefix="/api", tags=["ai"])


def _ready_provider(request: Request):
    """Return a ready provider, or raise 503 with the reason (Ollama stopped, model missing) and next step."""
    provider = request.app.state.llm_provider_factory()
    status = provider.status()
    if not status.ready:
        raise HTTPException(503, status.error or "model is not available")
    return provider


@router.get("/ai/status", response_model=AiStatus, summary="Ollama status and pending evaluation work")
def ai_status(request: Request, db: DB) -> dict:
    settings = request.app.state.settings
    provider = request.app.state.llm_provider_factory()
    status = provider.status()
    context = build_context(db, settings, provider.model)
    scan = scan_articles(db, context, settings)
    relevance_min, importance_min = thresholds_from(settings)
    return {
        "ollama": {"reachable": status.reachable, "model": status.model, "model_installed": status.model_installed, "error": status.error},
        "profile_version": context.profile_version, "prompt_version": context.prompt_version,
        "freshness_days": settings["prefilter"]["freshness_days"],
        "pending": len(scan.candidates), "up_to_date": scan.up_to_date, "given_up": scan.given_up, "rejected": scan.rejected,
        "relevance_threshold": relevance_min, "importance_threshold": importance_min,
    }


@router.post("/runs/evaluate", response_model=CollectStarted, status_code=202, summary="Evaluate pending articles (background)")
def start_evaluation(request: Request, body: EvaluateRequest | None = None) -> dict:
    """Only processes articles that need it (new, edited, stale). 503 if Ollama is stopped or model is
    missing; 409 if a run is already active. Poll: GET /api/runs/{run_id}."""
    _ready_provider(request)
    run_id, started = request.app.state.collector.start(collect=False, evaluate=True, limit=body.limit if body else None)
    if not started:
        raise HTTPException(409, detail={"message": "a run is already in progress", "run_id": run_id})
    return {"run_id": run_id}


@router.post("/runs/{run_id}/cancel", response_model=CollectStarted, status_code=202, summary="Cancel current run")
def cancel_run(run_id: int, request: Request, db: DB) -> dict:
    """The in-flight article finishes evaluating, then the run stops (status "cancelled")."""
    if db.execute("SELECT 1 FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone() is None:
        raise HTTPException(404, "run not found")
    if not request.app.state.collector.cancel(run_id):
        raise HTTPException(409, "this run is not in progress")
    return {"run_id": run_id}


@router.put("/articles/{article_id}/override", response_model=ArticleEvaluation, summary="Manual decision (overrides AI)")
def put_override(article_id: int, body: OverridePut, db: DB) -> dict:
    """Override the AI decision: relevant / not relevant, important for DAILY, category. Never overwritten by
    re-evaluation. Setting a field to ``null`` clears it; when all are cleared, the article follows AI again."""
    if db.execute("SELECT 1 FROM articles WHERE id = ?", (article_id,)).fetchone() is None:
        raise HTTPException(404, "article not found")
    if body.category_key is not None and db.execute("SELECT 1 FROM categories WHERE key = ?", (body.category_key,)).fetchone() is None:
        raise HTTPException(422, f"unknown category: {body.category_key!r}")

    current = db.execute("SELECT relevant, daily, category_key FROM article_overrides WHERE article_id = ?", (article_id,)).fetchone()
    # SQLite returns 0/1: normalize to booleans (otherwise `1 is True` would be false and contradictions would slip through).
    values = (
        {"relevant": None if current["relevant"] is None else bool(current["relevant"]),
         "daily": None if current["daily"] is None else bool(current["daily"]), "category_key": current["category_key"]}
        if current else {"relevant": None, "daily": None, "category_key": None}
    )
    for field in body.model_fields_set:
        values[field] = getattr(body, field)
    if values["relevant"] is False and values["daily"] is True:
        raise HTTPException(422, 'an article cannot be marked "important" without being "relevant"')

    if all(value is None for value in values.values()):
        db.execute("DELETE FROM article_overrides WHERE article_id = ?", (article_id,))
    else:
        db.execute(
            "INSERT INTO article_overrides (article_id, relevant, daily, category_key, updated_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(article_id) DO UPDATE SET relevant = excluded.relevant, daily = excluded.daily,"
            " category_key = excluded.category_key, updated_at = excluded.updated_at",
            (article_id, None if values["relevant"] is None else int(values["relevant"]),
             None if values["daily"] is None else int(values["daily"]), values["category_key"], utc_now_iso()),
        )
    db.commit()
    return article_evaluation(db, article_id)


@router.delete("/articles/{article_id}/override", response_model=ArticleEvaluation, summary="Revert to AI decision")
def delete_override(article_id: int, db: DB) -> dict:
    if db.execute("SELECT 1 FROM articles WHERE id = ?", (article_id,)).fetchone() is None:
        raise HTTPException(404, "article not found")
    db.execute("DELETE FROM article_overrides WHERE article_id = ?", (article_id,))
    db.commit()
    return article_evaluation(db, article_id)


@router.post("/articles/{article_id}/reevaluate", response_model=ArticleEvaluation, summary="Re-evaluate an article now")
def reevaluate(article_id: int, request: Request, db: DB) -> dict:
    """Calls the model immediately for this article, even if old or rejected by prefilter (takes a few seconds).
    Manual overrides are untouched."""
    article = fetch_article(db, article_id)
    if article is None:
        raise HTTPException(404, "article not found")
    provider = _ready_provider(request)
    settings = request.app.state.settings
    record = evaluate_now(db, provider, build_context(db, settings, provider.model), settings, article)
    if not record.ok:
        raise HTTPException(502, f"evaluation failed: {record.error}")
    return article_evaluation(db, article_id)


@router.get("/categories", response_model=list[CategoryOut], summary="List configured categories")
def list_categories(db: DB) -> list[dict]:
    rows = db.execute("SELECT key, label, daily_section FROM categories ORDER BY position").fetchall()
    return [dict(row) for row in rows]
