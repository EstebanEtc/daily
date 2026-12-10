"""Évaluation incrémentale des articles par l'IA (DISCOVER).

Principe : on ne traite que ce qui en a BESOIN, article par article (pas par horodatage de dernière exécution) :
  * articles récents (fenêtre de fraîcheur), représentants de leur sujet, non écartés par le préfiltre ;
  * sans évaluation à jour. Une évaluation est périmée si le modèle, le prompt ou le profil ont changé, ou si
    la source a corrigé le titre / la description (empreinte du texte évalué) ;
  * un article qui échoue ``max_failed_attempts`` fois n'est plus réessayé tant que rien ne change.
Une exécution interrompue reprend donc exactement là où elle s'était arrêtée.
"""
from __future__ import annotations

import hashlib
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from app.ai.evaluator import EvalRecord, evaluate_article
from app.ai.prompts import build_messages, clean_description_for_prompt, load_text
from app.ai.provider import LLMProvider
from app.ai.schemas import evaluation_json_schema
from app.core.config import CONFIG_DIR, resolve_path
from app.selection.prefilter import apply_prefilter, freshness_since
from app.selection.profile import sync_profile
from app.selection.thresholds import apply_thresholds, flags_for, thresholds_from


@dataclass(frozen=True)
class EvalContext:
    """Tout ce qui, s'il change, rend une évaluation périmée."""

    model: str
    prompt_version: str       # « nom:empreinte du texte » : modifier le prompt change la version
    profile_version: int
    template: str
    profile: str
    categories: list[dict]
    scale_max: int


def build_context(connection: sqlite3.Connection, settings: dict, model: str) -> EvalContext:
    name = settings["ai"]["prompt"]
    template = load_text(CONFIG_DIR / "prompts" / f"{name}.md")
    profile = load_text(resolve_path(settings["ai"]["profile"]))
    categories = [dict(row) for row in connection.execute("SELECT key, label, daily_section FROM categories ORDER BY position")]
    return EvalContext(
        model=model,
        prompt_version=f"{name}:{hashlib.sha1(template.encode()).hexdigest()[:8]}",
        profile_version=sync_profile(connection, profile),
        template=template,
        profile=profile,
        categories=categories,
        scale_max=settings["ai"]["scale_max"],
    )


def input_hash(title: str, description: str | None) -> str:
    """Empreinte du texte réellement envoyé au modèle (titre + description nettoyée)."""
    return hashlib.sha1(f"{title}\n{clean_description_for_prompt(description)}".encode()).hexdigest()


@dataclass
class Candidate:
    article: dict
    reason: str            # "nouveau" | "texte modifié" | "configuration modifiée"


@dataclass
class Scan:
    candidates: list[Candidate] = field(default_factory=list)
    up_to_date: int = 0
    given_up: int = 0
    rejected: int = 0


_SCAN_SQL = """
SELECT a.id, a.title, a.description, a.published_at, a.first_seen_at,
       (SELECT s.name FROM article_sources x JOIN sources s ON s.id = x.source_id
         WHERE x.article_id = a.id ORDER BY x.source_id LIMIT 1) AS source_name,
       e.model AS e_model, e.prompt_version AS e_prompt, e.profile_version AS e_profile, e.input_hash AS e_hash
FROM articles a
JOIN v_article_representative v ON v.article_id = a.id
LEFT JOIN ai_evaluations e ON e.article_id = a.id AND e.is_current = 1 AND e.status = 'ok'
WHERE a.prefilter_status = :status AND COALESCE(a.published_at, a.first_seen_at) >= :since
ORDER BY COALESCE(a.published_at, a.first_seen_at) DESC, a.id DESC
"""


def scan_articles(connection: sqlite3.Connection, context: EvalContext, settings: dict, now: datetime | None = None) -> Scan:
    """Classe les articles récents : à évaluer, à jour, abandonnés (échecs répétés) ou écartés par le préfiltre.

    Applique d'abord le préfiltre (idempotent) : les décomptes reflètent ainsi toujours les règles ACTUELLES, même pour des
    articles collectés depuis la dernière évaluation.
    """
    apply_prefilter(connection, settings, now)
    since = freshness_since(settings, now)
    scan = Scan()
    scan.rejected = len(connection.execute(_SCAN_SQL, {"status": "rejected", "since": since}).fetchall())

    limit = settings["ai"]["max_failed_attempts"]
    for row in connection.execute(_SCAN_SQL, {"status": "passed", "since": since}):
        digest = input_hash(row["title"], row["description"])
        if row["e_model"] is None:
            reason = "nouveau"
        elif row["e_hash"] != digest:
            reason = "texte modifié"
        elif (row["e_model"], row["e_prompt"], row["e_profile"]) != (context.model, context.prompt_version, context.profile_version):
            reason = "configuration modifiée"
        else:
            scan.up_to_date += 1
            continue
        failures = connection.execute(
            "SELECT COUNT(*) FROM ai_evaluations WHERE article_id = ? AND status != 'ok' AND model = ?"
            " AND prompt_version = ? AND profile_version = ? AND input_hash = ?",
            (row["id"], context.model, context.prompt_version, context.profile_version, digest),
        ).fetchone()[0]
        if failures >= limit:
            scan.given_up += 1
            continue
        scan.candidates.append(Candidate({key: row[key] for key in ("id", "title", "description", "published_at", "source_name")}, reason))
    return scan


def store_result(
    connection: sqlite3.Connection, context: EvalContext, settings: dict, article: dict, record: EvalRecord, run_id: int | None
) -> None:
    """Enregistre le résultat. Un échec n'écrase JAMAIS une bonne évaluation existante (il est ajouté hors « courant »)."""
    relevance_min, importance_min = thresholds_from(settings)
    common = {
        "article_id": article["id"], "run_id": run_id, "model": context.model, "prompt_version": context.prompt_version,
        "profile_version": context.profile_version, "input_hash": input_hash(article["title"], article["description"]),
        "attempts": record.attempts, "latency_ms": record.latency_ms, "raw_response": record.raw,
    }
    if record.ok:
        evaluation = record.evaluation
        relevant, daily = flags_for(evaluation.relevance_score, evaluation.importance_score, relevance_min, importance_min)
        row = {
            **common, "status": "ok", "category_key": evaluation.category, "relevance_score": evaluation.relevance_score,
            "importance_score": evaluation.importance_score, "relevant": int(relevant), "daily": int(daily),
            "reason": evaluation.reason, "error": None, "is_current": 1,
        }
        connection.execute("UPDATE ai_evaluations SET is_current = 0 WHERE article_id = ? AND is_current = 1", (article["id"],))
    else:
        row = {
            **common, "status": "error" if record.technical_failure else "invalid_json", "category_key": None,
            "relevance_score": None, "importance_score": None, "relevant": None, "daily": None, "reason": None,
            "error": record.error, "is_current": 0,
        }
    columns = ", ".join(row)
    connection.execute(f"INSERT INTO ai_evaluations ({columns}) VALUES ({', '.join(':' + key for key in row)})", row)
    connection.commit()


def evaluate_now(
    connection: sqlite3.Connection, provider: LLMProvider, context: EvalContext, settings: dict, article: dict, run_id: int | None = None
) -> EvalRecord:
    """Évalue UN article (appel au modèle) et enregistre le résultat."""
    keys = [category["key"] for category in context.categories]
    schema = evaluation_json_schema(keys, context.scale_max)
    messages = build_messages(context.template, context.profile, context.categories, article, context.scale_max)
    record = evaluate_article(
        lambda conversation: provider.chat_json(conversation, schema), messages, set(keys), context.scale_max,
        settings["ollama"]["max_attempts"], article_id=article["id"],
    )
    store_result(connection, context, settings, article, record, run_id)
    return record


def fetch_article(connection: sqlite3.Connection, article_id: int) -> dict | None:
    row = connection.execute(
        """SELECT a.id, a.title, a.description, a.published_at,
                  (SELECT s.name FROM article_sources x JOIN sources s ON s.id = x.source_id
                    WHERE x.article_id = a.id ORDER BY x.source_id LIMIT 1) AS source_name
           FROM articles a WHERE a.id = ?""",
        (article_id,),
    ).fetchone()
    return dict(row) if row else None


@dataclass
class EvaluationOutcome:
    to_evaluate: int = 0
    evaluated: int = 0          # articles traités (réussis ou en échec)
    succeeded: int = 0
    failed: int = 0
    relevant: int = 0
    daily: int = 0
    deferred: int = 0           # candidats au-delà du plafond : repris au prochain passage
    cancelled: bool = False
    aborted: str | None = None  # cause d'un arrêt anticipé (Ollama ne répond plus)
    duration_s: float = 0.0


def run_evaluation(
    connection: sqlite3.Connection,
    provider: LLMProvider,
    context: EvalContext,
    settings: dict,
    run_id: int | None = None,
    should_cancel: Callable[[], bool] = lambda: False,
    limit: int | None = None,
    on_progress: Callable[[int, int, Candidate, EvalRecord], None] | None = None,
) -> EvaluationOutcome:
    """Évalue les articles qui en ont besoin, du plus récent au plus ancien, jusqu'au plafond.

    S'arrête proprement si ``should_cancel()`` devient vrai (l'article en cours est terminé) ou si le modèle cesse de
    répondre ``max_consecutive_errors`` fois de suite. Aucune exception n'est levée pour un article en échec.
    """
    started = time.monotonic()
    outcome = EvaluationOutcome()

    apply_thresholds(connection, *thresholds_from(settings))
    scan = scan_articles(connection, context, settings)
    cap = min(limit, settings["ai"]["max_articles_per_run"]) if limit else settings["ai"]["max_articles_per_run"]
    todo = scan.candidates[:cap]
    outcome.to_evaluate, outcome.deferred = len(todo), len(scan.candidates) - len(todo)

    if run_id is not None:
        connection.execute(
            "UPDATE pipeline_runs SET stage = 'evaluate', articles_to_evaluate = ?, ollama_model = ?, prompt_version = ? WHERE id = ?",
            (outcome.to_evaluate, context.model, context.prompt_version, run_id),
        )
        connection.commit()

    consecutive_errors = 0
    for position, candidate in enumerate(todo, start=1):
        if should_cancel():
            outcome.cancelled = True
            break
        record = evaluate_now(connection, provider, context, settings, candidate.article, run_id)
        outcome.evaluated += 1
        if record.ok:
            outcome.succeeded += 1
            consecutive_errors = 0
            relevant, daily = flags_for(record.evaluation.relevance_score, record.evaluation.importance_score, *thresholds_from(settings))
            outcome.relevant += relevant
            outcome.daily += daily
        else:
            outcome.failed += 1
            consecutive_errors = consecutive_errors + 1 if record.technical_failure else 0  # une réponse invalide n'est pas une panne
        if run_id is not None:
            connection.execute(
                "UPDATE pipeline_runs SET articles_evaluated = ?, articles_relevant = ?, articles_daily = ? WHERE id = ?",
                (outcome.evaluated, outcome.relevant, outcome.daily, run_id),
            )
            connection.commit()
        if on_progress:
            on_progress(position, len(todo), candidate, record)
        if consecutive_errors >= settings["ai"]["max_consecutive_errors"]:
            outcome.aborted = f"le modèle ne répond plus ({record.error})"
            break

    outcome.duration_s = time.monotonic() - started
    return outcome
