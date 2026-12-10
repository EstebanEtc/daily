"""Routes de l'IA : état d'Ollama, évaluation en arrière-plan, décisions manuelles, réévaluation d'un article."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response

from app.api.deps import DB
from app.api.models import AiStatus, ArticleEvaluation, CategoryOut, CollectStarted, EvaluateRequest, OverridePut
from app.api.queries import article_evaluation
from app.core.timeutil import utc_now_iso
from app.selection.evaluate import build_context, evaluate_now, fetch_article, scan_articles
from app.selection.thresholds import thresholds_from

router = APIRouter(prefix="/api", tags=["ia"])


def _ready_provider(request: Request):
    """Fournisseur prêt, sinon 503 avec la raison (Ollama arrêté, modèle absent) et la marche à suivre."""
    provider = request.app.state.llm_provider_factory()
    status = provider.status()
    if not status.ready:
        raise HTTPException(503, status.error or "le modèle n'est pas disponible")
    return provider


@router.get("/ai/status", response_model=AiStatus, summary="État d'Ollama et travail d'évaluation en attente")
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


@router.post("/runs/evaluate", response_model=CollectStarted, status_code=202, summary="Évaluer les articles en attente (arrière-plan)")
def start_evaluation(request: Request, body: EvaluateRequest | None = None) -> dict:
    """Ne traite que les articles qui en ont besoin (nouveaux, corrigés, périmés). 503 si Ollama est arrêté ou si le modèle
    manque ; 409 si une exécution est déjà en cours. Suivi : GET /api/runs/{run_id}."""
    _ready_provider(request)
    run_id, started = request.app.state.collector.start(collect=False, evaluate=True, limit=body.limit if body else None)
    if not started:
        raise HTTPException(409, detail={"message": "une exécution est déjà en cours", "run_id": run_id})
    return {"run_id": run_id}


@router.post("/runs/{run_id}/cancel", response_model=CollectStarted, status_code=202, summary="Annuler l'exécution en cours")
def cancel_run(run_id: int, request: Request, db: DB) -> dict:
    """L'article en cours d'évaluation est terminé, puis l'exécution s'arrête (statut « cancelled »)."""
    if db.execute("SELECT 1 FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone() is None:
        raise HTTPException(404, "exécution introuvable")
    if not request.app.state.collector.cancel(run_id):
        raise HTTPException(409, "cette exécution n'est pas en cours")
    return {"run_id": run_id}


@router.put("/articles/{article_id}/override", response_model=ArticleEvaluation, summary="Décision manuelle (prime sur l'IA)")
def put_override(article_id: int, body: OverridePut, db: DB) -> dict:
    """Corrige la décision de l'IA : pertinent / pas pertinent, important pour DAILY, catégorie. Jamais écrasée par une
    réévaluation. Un champ à ``null`` est retiré ; si plus rien n'est défini, l'article suit de nouveau l'IA."""
    if db.execute("SELECT 1 FROM articles WHERE id = ?", (article_id,)).fetchone() is None:
        raise HTTPException(404, "article introuvable")
    if body.category_key is not None and db.execute("SELECT 1 FROM categories WHERE key = ?", (body.category_key,)).fetchone() is None:
        raise HTTPException(422, f"catégorie inconnue : {body.category_key!r}")

    current = db.execute("SELECT relevant, daily, category_key FROM article_overrides WHERE article_id = ?", (article_id,)).fetchone()
    # SQLite renvoie 0/1 : on normalise en booléens (sinon `1 is True` serait faux et les contradictions passeraient).
    values = (
        {"relevant": None if current["relevant"] is None else bool(current["relevant"]),
         "daily": None if current["daily"] is None else bool(current["daily"]), "category_key": current["category_key"]}
        if current else {"relevant": None, "daily": None, "category_key": None}
    )
    for field in body.model_fields_set:
        values[field] = getattr(body, field)
    if values["relevant"] is False and values["daily"] is True:
        raise HTTPException(422, "un article ne peut pas être « important » sans être « pertinent »")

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


@router.delete("/articles/{article_id}/override", response_model=ArticleEvaluation, summary="Revenir à la décision de l'IA")
def delete_override(article_id: int, db: DB) -> dict:
    if db.execute("SELECT 1 FROM articles WHERE id = ?", (article_id,)).fetchone() is None:
        raise HTTPException(404, "article introuvable")
    db.execute("DELETE FROM article_overrides WHERE article_id = ?", (article_id,))
    db.commit()
    return article_evaluation(db, article_id)


@router.post("/articles/{article_id}/reevaluate", response_model=ArticleEvaluation, summary="Réévaluer un article maintenant")
def reevaluate(article_id: int, request: Request, db: DB) -> dict:
    """Appelle le modèle tout de suite pour cet article, même s'il est ancien ou écarté par le préfiltre (quelques secondes).
    Les décisions manuelles ne sont pas touchées."""
    article = fetch_article(db, article_id)
    if article is None:
        raise HTTPException(404, "article introuvable")
    provider = _ready_provider(request)
    settings = request.app.state.settings
    record = evaluate_now(db, provider, build_context(db, settings, provider.model), settings, article)
    if not record.ok:
        raise HTTPException(502, f"l'évaluation a échoué : {record.error}")
    return article_evaluation(db, article_id)


@router.get("/categories", response_model=list[CategoryOut], summary="Liste des thèmes configurés")
def list_categories(db: DB) -> list[dict]:
    rows = db.execute("SELECT key, label, daily_section FROM categories ORDER BY position").fetchall()
    return [dict(row) for row in rows]
