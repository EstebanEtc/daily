#!/usr/bin/env python3
"""Compare des modèles Ollama sur vos articles étiquetés (voir scripts/label_articles.py).

Aucune écriture en base : les résultats vont dans data/benchmark/.

Usage (environnement virtuel actif, application Ollama lancée) :
    python scripts/benchmark_ollama.py --model qwen2.5:7b
    python scripts/benchmark_ollama.py --model qwen2.5:7b --scale 3     # scores sur 4 niveaux (0 à 3)
    python scripts/benchmark_ollama.py --model qwen3:8b --limit 10      # essai rapide
    python scripts/benchmark_ollama.py --compare                        # tableau des passages déjà faits
    python scripts/benchmark_ollama.py --rescore                        # recalcule tout avec vos étiquettes actuelles
                                                                        # (sans réinterroger les modèles)
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ai.ollama import OllamaClient, OllamaError  # noqa: E402
from app.ai.prompts import build_messages, load_text  # noqa: E402
from app.ai.schemas import evaluation_json_schema  # noqa: E402
from app.benchmark.report import build_markdown, build_summary, comparison_table  # noqa: E402
from app.benchmark.runner import EvalRecord, evaluate_article  # noqa: E402
from app.benchmark.sample import fetch_articles, load_labels, load_sample  # noqa: E402
from app.benchmark.traps import TRAPS  # noqa: E402
from app.core.config import CONFIG_DIR, PROJECT_ROOT, load_categories, load_settings, resolve_path  # noqa: E402
from app.db.connection import connect  # noqa: E402

BENCH_DIR = PROJECT_ROOT / "data" / "benchmark"
PROMPT_FILE = CONFIG_DIR / "prompts" / "evaluate_v0.md"
PROFILE_FILE = CONFIG_DIR / "profile.md"


def tag_for(model: str, scale: int) -> str:
    return f"{model.replace(':', '_').replace('/', '_')}_s{scale}"


def write_outputs(tag: str, summary: dict, markdown: str) -> None:
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    (BENCH_DIR / f"summary_{tag}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    (BENCH_DIR / f"report_{tag}.md").write_text(markdown, encoding="utf-8")


def rescore_all(settings: dict, labels: dict) -> int:
    """Recalcule résumés et rapports à partir des évaluations enregistrées et des étiquettes ACTUELLES."""
    files = sorted(BENCH_DIR.glob("records_*.json"))
    if not files:
        print("Aucune évaluation enregistrée : relancez le benchmark (les anciens passages n'avaient pas été sauvegardés).")
        return 1
    connection = connect(resolve_path(settings["paths"]["database"]))
    traps_by_id = {trap["id"]: trap for trap in TRAPS}
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        records = [EvalRecord.from_dict(item) for item in data["records"]]
        trap_results = [(traps_by_id[item["trap_id"]], EvalRecord.from_dict(item["record"])) for item in data["traps"]]
        articles = {a["id"]: a for a in fetch_articles(connection, [r.article_id for r in records])}
        summary = build_summary(data["model"], data["scale_max"], records, labels, trap_results, settings["selection"])
        write_outputs(tag_for(data["model"], data["scale_max"]), summary,
                      build_markdown(summary, records, articles, labels, trap_results))
        print(f"recalculé : {data['model']} (0-{data['scale_max']})")
    print()
    print_comparison()
    return 0


def comparison_text() -> str:
    summaries = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(BENCH_DIR.glob("summary_*.json"))]
    if not summaries:
        return "Aucun passage enregistré pour l'instant."
    return comparison_table(summaries, load_labels(BENCH_DIR / "labels.json"))


def print_comparison() -> None:
    print(comparison_text())


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark de modèles Ollama.")
    parser.add_argument("--model", help="nom du modèle, ex. qwen2.5:7b")
    parser.add_argument("--scale", type=int, choices=(10, 3), default=10,
                        help="échelle des scores : 10 (0 à 10) ou 3 (0 à 3, quatre niveaux)")
    parser.add_argument("--limit", type=int, help="n'évalue que les N premiers articles étiquetés")
    parser.add_argument("--compare", action="store_true", help="affiche le tableau comparatif et quitte")
    parser.add_argument("--rescore", action="store_true",
                        help="recalcule les résultats avec vos étiquettes actuelles, sans appeler les modèles")
    arguments = parser.parse_args()

    if arguments.compare:
        print_comparison()
        return 0
    if not arguments.model and not arguments.rescore:
        parser.error("--model est requis (ou --compare, ou --rescore)")

    settings = load_settings()
    sample, labels = load_sample(BENCH_DIR / "sample.json"), load_labels(BENCH_DIR / "labels.json")
    if not sample or not labels:
        print("Aucun jeu de référence : lancez d'abord  python scripts/label_articles.py")
        return 1
    if arguments.rescore:
        return rescore_all(settings, labels)

    config = settings["ollama"]
    client = OllamaClient(config["host"], config["request_timeout_seconds"], config["num_ctx"], config["keep_alive"])
    try:
        if not client.has_model(arguments.model):
            print(f"Modèle {arguments.model} absent : ollama pull {arguments.model}")
            return 1
    except OllamaError as error:
        print(f"✗ {error}")
        return 1

    categories = load_categories()
    category_keys = [item["key"] for item in categories]
    template, profile = load_text(PROMPT_FILE), load_text(PROFILE_FILE)
    schema = evaluation_json_schema(category_keys, arguments.scale)
    connection = connect(resolve_path(settings["paths"]["database"]))

    labelled_ids = [article_id for article_id in sample if article_id in labels][: arguments.limit]
    articles = {a["id"]: a for a in fetch_articles(connection, labelled_ids)}

    def chat(messages):
        return client.chat_json(arguments.model, messages, schema, temperature=config["temperature"],
                                num_predict=config["num_predict"])

    def run(article: dict):
        messages = build_messages(template, profile, categories, article, arguments.scale)
        return evaluate_article(chat, messages, set(category_keys), arguments.scale,
                                config["max_attempts"], article_id=article["id"])

    print(f"Modèle {arguments.model}, échelle 0-{arguments.scale}, {len(articles)} articles + {len(TRAPS)} pièges.")
    print("Échauffement (chargement du modèle en mémoire, non chronométré)...")
    try:
        chat(build_messages(template, profile, categories,
                            {"title": "Test", "description": "Test de chargement.", "source_name": "Test"}, arguments.scale))
    except OllamaError as error:
        print(f"✗ {error}")
        return 1

    records = []
    for position, article in enumerate(articles.values(), start=1):
        record = run(article)
        records.append(record)
        verdict = (f"relevant={record.evaluation.relevant!s:<5} daily={record.evaluation.daily!s:<5}"
                   if record.ok else f"INVALIDE ({record.error})")
        print(f"[{position}/{len(articles)}] {record.latency_ms / 1000:4.1f} s  {verdict}  {article['title'][:50]}")
    trap_results = [(trap, run(trap)) for trap in TRAPS]

    summary = build_summary(arguments.model, arguments.scale, records, labels, trap_results, settings["selection"])
    markdown = build_markdown(summary, records, articles, labels, trap_results)

    tag = tag_for(arguments.model, arguments.scale)
    write_outputs(tag, summary, markdown)
    (BENCH_DIR / f"records_{tag}.json").write_text(json.dumps({
        "model": arguments.model, "scale_max": arguments.scale,
        "records": [record.to_dict() for record in records],
        "traps": [{"trap_id": trap["id"], "record": record.to_dict()} for trap, record in trap_results],
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\nRapport détaillé : data/benchmark/report_{tag}.md\n")
    print(comparison_text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
