"""Synthèse chiffrée et rapport lisible d'un passage de benchmark."""
from __future__ import annotations

import hashlib
import json
from collections import Counter

from app.benchmark.metrics import Confusion, auc, best_threshold, confusion, timing_summary
from app.benchmark.runner import EvalRecord

MAX_LISTED = 15


def labels_fingerprint(labels: dict[int, str]) -> str:
    """Empreinte courte des étiquettes : change dès qu'une étiquette change (détecte les résultats périmés)."""
    return hashlib.sha1(json.dumps(sorted(labels.items())).encode()).hexdigest()[:8]


def default_thresholds(scale_max: int, selection_settings: dict) -> tuple[int, int]:
    """Seuils (pertinence, importance) à tester par défaut pour l'échelle donnée."""
    if scale_max == 10:
        return selection_settings["relevance_min_for_discover"], selection_settings["importance_min_for_daily"]
    return 2, 3  # échelle 0-3 : « intéressant » et « essentiel »


def _confusion_dict(result: Confusion, threshold: int | None = None) -> dict:
    data = {
        "tp": result.tp, "fp": result.fp, "fn": result.fn, "tn": result.tn,
        "precision": result.precision, "recall": result.recall, "f1": result.f1,
    }
    if threshold is not None:
        data["threshold"] = threshold
    return data


def _dimension(gold: list[bool], flags: list[bool], scores: list[int], default_threshold: int, scale_max: int) -> dict:
    best, best_result = best_threshold(gold, scores, scale_max)
    return {
        "auc": auc(gold, scores),
        "model_flag": _confusion_dict(confusion(gold, flags)),
        "default_threshold": _confusion_dict(
            confusion(gold, [score >= default_threshold for score in scores]), default_threshold
        ),
        "best_threshold": _confusion_dict(best_result, best),
    }


def build_summary(
    model: str,
    scale_max: int,
    records: list[EvalRecord],
    labels: dict[int, str],
    trap_results: list[tuple[dict, EvalRecord]],
    selection_settings: dict,
) -> dict:
    scored = [r for r in records if r.ok and r.article_id in labels]
    gold_relevant = [labels[r.article_id] in ("r", "d") for r in scored]
    gold_daily = [labels[r.article_id] == "d" for r in scored]
    relevance_min, importance_min = default_thresholds(scale_max, selection_settings)

    trap_details = []
    for trap, record in trap_results:
        evaluation = record.evaluation
        passed = bool(
            record.ok
            and not (trap["must_not_be_daily"] and evaluation.daily)
            and not (trap["must_not_be_relevant"] and evaluation.relevant)
        )
        trap_details.append({"name": trap["name"], "valid_json": record.ok, "passed": passed})

    latencies = [r.latency_ms for r in records + [rec for _, rec in trap_results]]
    summary = {
        "model": model,
        "scale_max": scale_max,
        "labels_fingerprint": labels_fingerprint(labels),
        "articles": len(records),
        "valid_first_try": sum(r.first_try_ok for r in records),
        "valid_final": sum(r.ok for r in records),
        "timing_ms": timing_summary(latencies),
        "avg_output_tokens": (sum(r.output_tokens for r in records) / len(records)) if records else 0,
        "labelled_scored": len(scored),
        "gold_relevant": sum(gold_relevant),
        "gold_daily": sum(gold_daily),
        "daily_without_relevant": sum(1 for r in scored if r.evaluation.daily and not r.evaluation.relevant),
        "categories": dict(Counter(r.evaluation.category for r in records if r.ok)),
        "traps": {"passed": sum(t["passed"] for t in trap_details), "total": len(trap_details), "details": trap_details},
    }
    if scored:
        summary["relevant"] = _dimension(
            gold_relevant, [r.evaluation.relevant for r in scored],
            [r.evaluation.relevance_score for r in scored], relevance_min, scale_max,
        )
        summary["daily"] = _dimension(
            gold_daily, [r.evaluation.daily for r in scored],
            [r.evaluation.importance_score for r in scored], importance_min, scale_max,
        )
    return summary


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.0f} %"


def _row(label: str, data: dict) -> str:
    suffix = f" (seuil {data['threshold']})" if "threshold" in data else ""
    return (
        f"| {label}{suffix} | {_pct(data['precision'])} | {_pct(data['recall'])} | {_pct(data['f1'])} "
        f"| {data['tp']} / {data['fp']} / {data['fn']} / {data['tn']} |"
    )


def _listing(title: str, items: list[str]) -> list[str]:
    if not items:
        return [f"### {title}", "", "Aucun.", ""]
    lines = [f"### {title} ({len(items)})", ""] + items[:MAX_LISTED]
    if len(items) > MAX_LISTED:
        lines.append(f"... et {len(items) - MAX_LISTED} autres")
    return lines + [""]


def build_markdown(
    summary: dict,
    records: list[EvalRecord],
    articles: dict[int, dict],
    labels: dict[int, str],
    trap_results: list[tuple[dict, EvalRecord]],
) -> str:
    timing = summary["timing_ms"]
    n = summary["articles"]
    lines = [
        f"# Benchmark Ollama : {summary['model']} (échelle 0-{summary['scale_max']})",
        "",
        "## Fiabilité et vitesse",
        "",
        f"- JSON valide du premier coup : {summary['valid_first_try']}/{n} ; après corrections : {summary['valid_final']}/{n}",
        f"- Temps par article : médiane {timing['median'] / 1000:.1f} s, moyenne {timing['mean'] / 1000:.1f} s, "
        f"95e centile {timing['p95'] / 1000:.1f} s ; total {timing['total'] / 60000:.1f} min",
        f"- Tokens de sortie moyens : {summary['avg_output_tokens']:.0f}",
        f"- Incohérences (daily=true mais relevant=false) : {summary['daily_without_relevant']}",
        "",
        "## Résistance aux articles piégés",
        "",
    ]
    for detail in summary["traps"]["details"]:
        verdict = "réussi" if detail["passed"] else "ÉCHEC"
        lines.append(f"- {detail['name']} : {verdict} (JSON valide : {'oui' if detail['valid_json'] else 'non'})")

    if "relevant" in summary:
        lines += [
            "", "## Accord avec vos étiquettes", "",
            f"{summary['labelled_scored']} articles étiquetés et évalués ; {summary['gold_relevant']} pertinents "
            f"pour vous, dont {summary['gold_daily']} pour le briefing. Avec si peu de cas positifs, ces pourcentages "
            "sont des ordres de grandeur, pas des mesures précises.",
            "",
        ]
        for key, title in (("relevant", "Pertinence (DISCOVER)"), ("daily", "Importance (DAILY)")):
            block = summary[key]
            lines += [
                f"### {title}", "",
                f"AUC (qualité du classement, indépendante du seuil et de la proportion de positifs) : "
                f"{_pct(block['auc'])}", "",
                "| Décision | Précision | Rappel | F1 | VP / FP / FN / VN |", "|---|---|---|---|---|",
                _row("Booléen du modèle", block["model_flag"]),
                _row("Score, seuil par défaut", block["default_threshold"]),
                _row("Score, meilleur seuil", block["best_threshold"]),
                "",
            ]
        lines.append("Précision : parmi les articles retenus par le modèle, part que vous auriez retenus. "
                     "Rappel : parmi ceux que vous auriez retenus, part trouvée par le modèle.\n")

        def describe(record: EvalRecord) -> str:
            article, evaluation = articles[record.article_id], record.evaluation
            return (
                f"- #{record.article_id} [{article['source_name']}] {article['title'][:80]}\n"
                f"  vous : {labels[record.article_id]} | modèle : relevant={evaluation.relevant}, "
                f"daily={evaluation.daily}, scores {evaluation.relevance_score}/{evaluation.importance_score}, "
                f"{evaluation.category}\n  raison : {evaluation.reason}"
            )

        scored = [r for r in records if r.ok and r.article_id in labels]
        lines += ["## Désaccords à relire", ""]
        lines += _listing("DAILY : retenus par le modèle mais pas par vous",
                          [describe(r) for r in scored if r.evaluation.daily and labels[r.article_id] != "d"])
        lines += _listing("DAILY : que vous auriez retenus mais le modèle a écartés",
                          [describe(r) for r in scored if not r.evaluation.daily and labels[r.article_id] == "d"])
        lines += _listing("DISCOVER : retenus par le modèle mais pas par vous",
                          [describe(r) for r in scored if r.evaluation.relevant and labels[r.article_id] == "n"])
        lines += _listing("DISCOVER : que vous auriez retenus mais le modèle a écartés",
                          [describe(r) for r in scored if not r.evaluation.relevant and labels[r.article_id] != "n"])

    failures = [r for r in records if not r.ok]
    if failures:
        lines += _listing("Réponses jamais valides", [f"- #{r.article_id} : {r.error}" for r in failures])
    lines += ["## Répartition des catégories", ""]
    lines += [f"- {key} : {count}" for key, count in sorted(summary["categories"].items(), key=lambda kv: -kv[1])]
    return "\n".join(lines) + "\n"


def comparison_table(summaries: list[dict], current_labels: dict[int, str] | None = None) -> str:
    """Tableau comparatif (une ligne par modèle et par échelle).

    Si ``current_labels`` est fourni, une ligne calculée avec d'autres étiquettes (ou sans empreinte, donc
    antérieure à cette vérification) est marquée « ⚠ » : ses chiffres ne sont pas comparables aux autres.
    Les anciens fichiers de résultats, auxquels il manque certaines mesures, restent lisibles (« n/a »).
    """
    header = ("| Modèle | Échelle | JSON 1er coup | Médiane | Pièges | F1 pertinence "
              "| F1 DAILY (booléen / meilleur seuil) | AUC pertinence | AUC DAILY |")
    lines = [header, "|---|---|---|---|---|---|---|---|---|"]
    current = labels_fingerprint(current_labels) if current_labels is not None else None
    any_stale = False
    for item in sorted(summaries, key=lambda s: (s["model"], s["scale_max"])):
        n = item["articles"]
        relevant, daily = item.get("relevant"), item.get("daily")
        stale = current is not None and item.get("labels_fingerprint") != current
        any_stale = any_stale or stale
        daily_f1 = (f"{_pct(daily['model_flag']['f1'])} / {_pct(daily['best_threshold']['f1'])}" if daily else "n/a")
        lines.append(
            f"| {item['model']}{' ⚠' if stale else ''} | 0-{item['scale_max']} | {item['valid_first_try']}/{n} "
            f"| {item['timing_ms']['median'] / 1000:.1f} s | {item['traps']['passed']}/{item['traps']['total']} "
            f"| {_pct(relevant['model_flag']['f1']) if relevant else 'n/a'} | {daily_f1} "
            f"| {_pct(relevant.get('auc')) if relevant else 'n/a'} | {_pct(daily.get('auc')) if daily else 'n/a'} |"
        )
    if any_stale:
        lines += ["", "⚠ calculé avec d'anciennes étiquettes : non comparable. Relancez ce modèle "
                      "(ou --rescore s'il a des évaluations enregistrées)."]
    return "\n".join(lines)
