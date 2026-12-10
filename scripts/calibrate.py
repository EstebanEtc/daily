#!/usr/bin/env python3
"""Aide au réglage des seuils de décision (pertinence pour DISCOVER, importance pour DAILY).

Deux regards complémentaires, à partir des articles déjà évalués (python scripts/evaluate.py) :
  1. le FLUX RÉEL : combien d'articles par jour passent chaque seuil d'importance (le volume visé pour DAILY) ;
  2. vos ÉTIQUETTES (python scripts/label_articles.py, lots 1 et 2) : à partir de quel seuil les articles retenus sont ceux
     que vous retiendriez (précision, rappel, AUC).

La commande PROPOSE des valeurs ; elle ne modifie rien. Pour les appliquer, copiez-les dans config/settings.local.toml.

Usage (environnement virtuel actif) :
    python scripts/calibrate.py
    python scripts/calibrate.py --days 7 --target 12
    python scripts/calibrate.py --evaluate-labelled     # évalue d'abord vos articles étiquetés qui ne le sont pas encore (Ollama requis)
"""
import argparse
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ai.provider import OllamaProvider  # noqa: E402
from app.benchmark.metrics import auc  # noqa: E402
from app.benchmark.sample import load_all_labels  # noqa: E402
from app.core.config import PROJECT_ROOT, load_categories, load_settings, resolve_path  # noqa: E402
from app.core.timeutil import ISO_FORMAT  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.migrate import migrate  # noqa: E402
from app.db.seed import sync_categories  # noqa: E402
from app.selection.calibration import (  # noqa: E402
    daily_volume, propose_importance_threshold, recommend_threshold, score_distribution, threshold_table, volume_ceiling_threshold,
)
from app.selection.evaluate import build_context, evaluate_now, fetch_article  # noqa: E402
from app.selection.thresholds import thresholds_from  # noqa: E402

BENCH_DIR = PROJECT_ROOT / "data" / "benchmark"
CURRENT = "e.is_current = 1 AND e.status = 'ok'"


def pct(value):
    return "  n/a" if value is None else f"{value * 100:4.0f}%"


def bars(counts, width=30):
    peak = max(counts) or 1
    return [f"  {score:>2} | {'█' * round(width * count / peak):<{width}} {count}" for score, count in enumerate(counts)]


def evaluate_missing(connection, settings, labels):
    provider = OllamaProvider(settings["ollama"])
    status = provider.status()
    if not status.ready:
        print(f"✗ {status.error}  (--evaluate-labelled demande Ollama)")
        return False
    context = build_context(connection, settings, provider.model)
    missing = [
        article_id for article_id in labels
        if connection.execute(f"SELECT 1 FROM ai_evaluations e WHERE e.article_id = ? AND {CURRENT} AND e.model = ? AND e.prompt_version = ? AND e.profile_version = ?",
                              (article_id, context.model, context.prompt_version, context.profile_version)).fetchone() is None
    ]
    print(f"{len(missing)} article(s) étiqueté(s) à évaluer avec la configuration actuelle...")
    for position, article_id in enumerate(missing, start=1):
        article = fetch_article(connection, article_id)
        if article is None:
            continue
        record = evaluate_now(connection, provider, context, settings, article)
        print(f"  [{position}/{len(missing)}] {'ok' if record.ok else '✗ ' + str(record.error)}  {article['title'][:70]}", flush=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Aide au réglage des seuils.")
    parser.add_argument("--days", type=int, help="fenêtre du flux réel, en jours (défaut : [prefilter] freshness_days)")
    parser.add_argument("--target", type=float, help="plafond d'articles DAILY par jour (défaut : [calibration] daily_target_per_day)")
    parser.add_argument("--evaluate-labelled", action="store_true", help="évalue d'abord les articles étiquetés qui ne le sont pas")
    arguments = parser.parse_args()

    settings = load_settings()
    scale = settings["ai"]["scale_max"]
    relevance_min, importance_min = thresholds_from(settings)
    days = arguments.days or settings["prefilter"]["freshness_days"]
    target = arguments.target or settings["calibration"]["daily_target_per_day"]
    connection = connect(resolve_path(settings["paths"]["database"]))
    migrate(connection)
    sync_categories(connection, load_categories())
    labels = load_all_labels(BENCH_DIR)

    if arguments.evaluate_labelled:
        if not labels:
            print("Aucune étiquette : lancez d'abord  python scripts/label_articles.py")
            return 1
        if not evaluate_missing(connection, settings, labels):
            return 1
        print()

    # ------------------------------------------------------------ flux réel
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime(ISO_FORMAT)
    flow = connection.execute(
        f"""SELECT substr(COALESCE(a.published_at, a.first_seen_at), 1, 10) AS day, e.relevance_score, e.importance_score
            FROM articles a JOIN ai_evaluations e ON e.article_id = a.id AND {CURRENT}
            WHERE a.id IN (SELECT article_id FROM v_article_representative) AND COALESCE(a.published_at, a.first_seen_at) >= ?""",
        (since,),
    ).fetchall()
    if not flow:
        print(f"Aucun article évalué sur les {days} derniers jours : lancez d'abord  python scripts/evaluate.py")
        return 1
    by_day = defaultdict(list)
    for row in flow:
        by_day[row["day"]].append(row["importance_score"])

    print(f"FLUX RÉEL : {len(flow)} articles évalués sur {len(by_day)} jour(s) (fenêtre de {days} jours)\n")
    print("Répartition des scores de pertinence :")
    print("\n".join(bars(score_distribution([r["relevance_score"] for r in flow], scale))))
    print("\nRépartition des scores d'importance :")
    print("\n".join(bars(score_distribution([r["importance_score"] for r in flow], scale))))

    volume_threshold = volume_ceiling_threshold(by_day, target, scale)
    print(f"\nVolume DAILY selon le seuil d'importance (moyenne par jour ; plafond visé : {target:g} par jour, jamais un objectif)")
    for threshold in range(1, scale + 1):
        volume = daily_volume(by_day, threshold)
        flag = "  <- seuil actuel" if threshold == importance_min else ""
        flag += "  <- plus bas seuil sous le plafond" if threshold == volume_threshold else ""
        print(f"  importance ≥ {threshold:>2} : {volume:5.1f} articles/jour{flag}")

    # ------------------------------------------------------------ vos étiquettes
    labelled = []
    for article_id, label in labels.items():
        row = connection.execute(f"SELECT e.relevance_score, e.importance_score FROM ai_evaluations e WHERE e.article_id = ? AND {CURRENT}", (article_id,)).fetchone()
        if row is not None:
            labelled.append((label, row["relevance_score"], row["importance_score"]))
    print(f"\nVOS ÉTIQUETTES : {len(labels)} au total, dont {len(labelled)} avec une évaluation courante")
    relevance_recommendation = importance_quality = None
    if len(labelled) < 20:
        print("  Trop peu d'articles étiquetés ET évalués pour juger de la qualité (20 au minimum).")
        print("  Étiquetez un 2ᵉ lot (python scripts/label_articles.py --batch 2) et/ou lancez --evaluate-labelled.")
    else:
        for title, gold_of, scores, current in (
            ("PERTINENCE (DISCOVER) : « pertinent » = étiquettes r ou d", lambda label: label in ("r", "d"), [x[1] for x in labelled], relevance_min),
            ("IMPORTANCE (DAILY) : « important » = étiquette d", lambda label: label == "d", [x[2] for x in labelled], importance_min),
        ):
            gold = [gold_of(label) for label, _, _ in labelled]
            print(f"\n{title}\n  {sum(gold)} positifs sur {len(gold)} · AUC (qualité du classement) : {pct(auc(gold, scores))}")
            best = recommend_threshold(gold, scores, scale)
            if title.startswith("PERTINENCE"):
                relevance_recommendation = best
            else:
                importance_quality = best
            print("  seuil   retenus  précision  rappel     F1")
            for row in threshold_table(gold, scores, scale):
                flag = "  <- actuel" if row.threshold == current else ""
                flag += "  <- milieu du plateau des meilleurs F1" if row.threshold == best else ""
                print(f"   ≥{row.threshold:>2}    {row.selected:>5}     {pct(row.precision)}   {pct(row.recall)}  {pct(row.f1)}{flag}")
        print("\n  Avec peu de positifs, ces pourcentages sont des ordres de grandeur : fiez-vous aux tendances, pas à un point.")

    # ------------------------------------------------------------ proposition
    print("\n" + "─" * 70)
    print("PROPOSITION (à copier dans config/settings.local.toml, rien n'est modifié) :\n")
    importance_proposal = propose_importance_threshold(volume_threshold, importance_quality, importance_min)
    print("[selection]")
    print(f"relevance_min_for_discover = {relevance_recommendation or relevance_min}"
          + ("   # milieu du plateau des meilleurs F1 sur vos étiquettes" if relevance_recommendation else "   # inchangé : pas assez d'étiquettes"))
    reference = (f"qualité sur vos étiquettes ≥ {importance_quality}" if importance_quality is not None else f"seuil actuel {importance_min}, faute d'étiquettes")
    print(f"importance_min_for_daily = {importance_proposal}   # le plus exigeant entre le plafond de volume (≥ {volume_threshold}) et la {reference}")
    print(f"                                                   → ≈ {daily_volume(by_day, importance_proposal):.1f} article(s)/jour sur le flux évalué ; aucun minimum n'est imposé")
    print("\nAprès modification, les évaluations existantes sont recalculées au prochain démarrage, sans rappeler le modèle.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
