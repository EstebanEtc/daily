#!/usr/bin/env python3
"""Évalue avec le modèle (Ollama) les articles récents qui en ont besoin : c'est ce qui alimente DISCOVER.

INCRÉMENTAL : seuls sont évalués les articles récents, représentants de leur sujet, non écartés par le préfiltre, et
sans évaluation à jour (nouveaux, texte corrigé par la source, ou modèle / prompt / profil modifié). Relancer la commande
ne refait donc rien. Ctrl+C : l'article en cours est terminé, puis l'évaluation s'arrête (reprise possible).

Prérequis : l'application Ollama est lancée (icône dans la barre de menus) et le modèle est installé.

Usage (environnement virtuel actif) :
    python scripts/evaluate.py                 # évalue ce qui est en attente (plafond : [ai] max_articles_per_run)
    python scripts/evaluate.py --dry-run       # montre ce qui serait évalué, sans appeler le modèle
    python scripts/evaluate.py --limit 20      # n'évalue que les 20 articles les plus récents
"""
import argparse
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ai.provider import OllamaProvider  # noqa: E402
from app.core.config import load_categories, load_settings, resolve_path  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.migrate import migrate  # noqa: E402
from app.db.seed import sync_categories  # noqa: E402
from app.pipeline.collect import create_run  # noqa: E402
from app.pipeline.runs import finish_run  # noqa: E402
from app.selection.evaluate import build_context, run_evaluation, scan_articles  # noqa: E402
from app.selection.thresholds import apply_thresholds, flags_for, thresholds_from  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Évalue les articles récents avec le modèle.")
    parser.add_argument("--limit", type=int, help="nombre maximal d'articles à évaluer")
    parser.add_argument("--dry-run", action="store_true", help="liste ce qui serait évalué, sans appeler le modèle")
    arguments = parser.parse_args()

    settings = load_settings()
    connection = connect(resolve_path(settings["paths"]["database"]))
    migrate(connection)
    sync_categories(connection, load_categories())
    relevance_min, importance_min = thresholds_from(settings)
    apply_thresholds(connection, relevance_min, importance_min)

    provider = OllamaProvider(settings["ollama"])
    if not arguments.dry_run:
        status = provider.status()
        if not status.ready:
            print(f"✗ {status.error}")
            if not status.reachable:
                print("  Lancez l'application Ollama (icône dans la barre de menus), puis relancez cette commande.")
            return 1

    context = build_context(connection, settings, provider.model)
    scan = scan_articles(connection, context, settings)
    reasons = {}
    for candidate in scan.candidates:
        reasons[candidate.reason] = reasons.get(candidate.reason, 0) + 1
    detail = ", ".join(f"{count} {reason}" for reason, count in reasons.items()) or "rien"
    print(f"Modèle {context.model} · profil v{context.profile_version} · fenêtre de {settings['prefilter']['freshness_days']} jours")
    print(f"À évaluer : {len(scan.candidates)} ({detail}) · à jour : {scan.up_to_date} · "
          f"abandonnés après échecs : {scan.given_up} · écartés par le préfiltre : {scan.rejected}")

    cap = min(arguments.limit or 10**9, settings["ai"]["max_articles_per_run"])
    if arguments.dry_run:
        for candidate in scan.candidates[:15]:
            print(f"  - [{candidate.reason}] {candidate.article['title'][:90]}")
        if len(scan.candidates) > 15:
            print(f"  ... et {len(scan.candidates) - 15} autres")
        print(f"(une vraie exécution en traiterait {min(len(scan.candidates), cap)})")
        return 0
    if not scan.candidates:
        print("Rien à évaluer.")
        return 0

    cancel = {"requested": False}

    def on_interrupt(signum, frame):
        if cancel["requested"]:
            raise KeyboardInterrupt
        cancel["requested"] = True
        print("\n  Arrêt demandé : l'article en cours est terminé, puis l'évaluation s'arrête (Ctrl+C encore pour forcer).", flush=True)

    previous_handler = signal.signal(signal.SIGINT, on_interrupt)

    def on_progress(position, total, candidate, record):
        title = candidate.article["title"][:60]
        if record.ok:
            evaluation = record.evaluation
            relevant, daily = flags_for(evaluation.relevance_score, evaluation.importance_score, relevance_min, importance_min)
            mark = "DAILY" if daily else ("DISCOVER" if relevant else "·")
            print(f"[{position:>3}/{total}] {record.latency_ms / 1000:4.1f} s  pertinence {evaluation.relevance_score:>2}  "
                  f"importance {evaluation.importance_score:>2}  {mark:<8} {title}", flush=True)
        else:
            print(f"[{position:>3}/{total}] {record.latency_ms / 1000:4.1f} s  ✗ échec : {record.error}  {title}", flush=True)

    run_id = create_run(connection, "manual", [])
    try:
        outcome = run_evaluation(connection, provider, context, settings, run_id=run_id, should_cancel=lambda: cancel["requested"],
                                 limit=arguments.limit, on_progress=on_progress)
    finally:
        signal.signal(signal.SIGINT, previous_handler)

    if outcome.cancelled:
        finish_run(connection, run_id, "cancelled", note=f"{outcome.evaluated}/{outcome.to_evaluate} évalués avant l'arrêt")
    elif outcome.aborted:
        finish_run(connection, run_id, "failed", error=outcome.aborted)
    else:
        finish_run(connection, run_id, "succeeded")

    average = outcome.duration_s / outcome.evaluated if outcome.evaluated else 0
    print(f"\n{outcome.succeeded} évalués, {outcome.failed} en échec ; {outcome.relevant} pertinents (seuil {relevance_min}), "
          f"{outcome.daily} importants (seuil {importance_min}) ; {outcome.duration_s / 60:.1f} min, {average:.1f} s par article.")
    if outcome.deferred:
        print(f"{outcome.deferred} article(s) restent à évaluer (plafond atteint) : relancez la commande pour la suite.")
    if outcome.cancelled:
        print("Évaluation interrompue : relancez la commande pour reprendre.")
    if outcome.aborted:
        print(f"✗ Arrêtée : {outcome.aborted}. Vérifiez qu'Ollama tourne, puis relancez : la reprise est automatique.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
