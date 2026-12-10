#!/usr/bin/env python3
"""Étiquetez un échantillon d'articles : c'est votre « jeu de référence » pour comparer les modèles.

Pour chaque article, répondez par une lettre puis Entrée :
  n  pas pour moi (hors sujet, bruit)
  r  pertinent : intéressant, mais pas assez important pour le briefing du matin (→ DISCOVER)
  d  important : à lire dans le briefing du matin (→ DAILY)
  s  passer          u  revenir à l'article précédent          q  quitter (vos réponses sont sauvegardées)

Répondez d'après le titre et la description seulement (c'est ce que verra le modèle).
Soyez sélectif avec « d » : la majorité des articles ne devraient pas l'être.
Vous pouvez interrompre et reprendre à tout moment.

Lots : le lot 1 (60 articles, 14 jours) est votre jeu de référence de départ. Le lot 2 (--batch 2 : 40 articles récents, jamais
déjà tirés) sert à VÉRIFIER les seuils de DISCOVER/DAILY : étiquetez-le AVANT de regarder les choix de l'IA, avec le critère strict
(« d » = dans le briefing d'une journée ordinaire où il n'y a de place que pour une dizaine d'articles au total).

Usage (environnement virtuel actif) :
    python scripts/label_articles.py                 # lot 1 : 60 articles des 14 derniers jours
    python scripts/label_articles.py --batch 2       # lot 2 : 40 articles récents, différents du lot 1
    python scripts/label_articles.py --count 80 --days 10 --new-sample   # nouvel échantillon du lot (écrase l'ancien)
    python scripts/label_articles.py --review d      # réexamine seulement les articles étiquetés « d »
"""
import argparse
import shutil
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.benchmark.sample import (  # noqa: E402
    batch_files, fetch_articles, load_all_samples, load_labels, load_sample, remove_label, review_queue, save_label,
    save_sample, select_sample,
)
from app.core.config import PROJECT_ROOT, load_settings, resolve_path  # noqa: E402
from app.db.connection import connect  # noqa: E402

BENCH_DIR = PROJECT_ROOT / "data" / "benchmark"


def show(position: int, total: int, article: dict, current: str | None) -> None:
    width = min(shutil.get_terminal_size().columns, 100) - 2
    print("\n" + "─" * width)
    print(f"[{position}/{total}] {article['source_name']} · {(article['published_at'] or '?')[:10]}"
          + (f"   (déjà étiqueté : {current})" if current else ""))
    print(textwrap.fill(article["title"], width))
    print()
    print(textwrap.fill(article["description"] or "(aucune description)", width))


def review(sample: list[int], articles: dict, letter: str, labels_file: Path) -> None:
    """Réexamine les articles étiquetés ``letter`` : on peut les garder ou changer leur étiquette."""
    if not labels_file.exists():
        print("Aucune étiquette à réviser.")
        return
    backup = labels_file.with_name(labels_file.stem + "_before_review.json")
    if not backup.exists():  # sauvegarde unique, avant la toute première révision
        shutil.copy(labels_file, backup)
        print(f"Étiquettes d'origine sauvegardées dans {backup.name}.")
    queue = review_queue(sample, load_labels(labels_file), letter)
    print(f"{len(queue)} article(s) étiqueté(s) « {letter} » à réexaminer.")
    if letter == "d":
        print("Critère : gardez « d » seulement si vous le mettriez dans le briefing d'une journée ORDINAIRE,\n"
              "où il n'y a de place que pour une dizaine d'articles au total (tous sujets confondus).\n"
              "Sinon : « r » (pertinent, pour DISCOVER) ou « n ».\n"
              "Entrée ou « k » = garder tel quel ; n / r / d = changer ; q = quitter.")
    for position, article_id in enumerate(queue, start=1):
        if article_id not in articles:
            continue
        show(position, len(queue), articles[article_id], letter)
        try:
            answer = input("\n[k/n/r/d/q] > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if answer == "q":
            return
        if answer in ("n", "r", "d") and answer != letter:
            save_label(labels_file, article_id, answer)
    labels = load_labels(labels_file)
    counts = {key: sum(1 for v in labels.values() if v == key) for key in "nrd"}
    print(f"\nÉtiquettes après révision : {counts['n']} non, {counts['r']} pertinents, {counts['d']} importants.")
    print("Recalculez les résultats sans relancer les modèles :  python scripts/benchmark_ollama.py --rescore")


def main() -> int:
    parser = argparse.ArgumentParser(description="Étiquetage d'un échantillon d'articles.")
    parser.add_argument("--batch", type=int, default=1, help="numéro du lot d'étiquettes (1 = jeu de départ, 2 = vérification)")
    parser.add_argument("--count", type=int, help="taille de l'échantillon (défaut : 60 pour le lot 1, 40 ensuite)")
    parser.add_argument("--days", type=int, help="ancienneté maximale des articles (défaut : 14 jours pour le lot 1, 7 ensuite)")
    parser.add_argument("--new-sample", action="store_true", help="tire un nouvel échantillon (écrase l'ancien)")
    parser.add_argument("--review", choices=("n", "r", "d"), help="réexamine les articles ayant cette étiquette")
    arguments = parser.parse_args()

    if arguments.batch < 1:
        parser.error("--batch commence à 1")
    first = arguments.batch == 1
    count, days = arguments.count or (60 if first else 40), arguments.days or (14 if first else 7)
    sample_file, labels_file = batch_files(BENCH_DIR, arguments.batch)

    connection = connect(resolve_path(load_settings()["paths"]["database"]))
    sample = None if arguments.new_sample else load_sample(sample_file)
    if sample is None:
        # Un nouveau lot ne reprend JAMAIS un article déjà tiré dans un autre lot.
        exclude = load_all_samples(BENCH_DIR) - set(load_sample(sample_file) or [])
        sample = select_sample(connection, count, days, exclude=exclude)
        if len(sample) < (20 if first else 10):
            print(f"Seulement {len(sample)} article(s) éligible(s) : lancez d'abord scripts/collect.py (et attendez de nouveaux articles).")
            return 1
        save_sample(sample_file, sample)
        print(f"Nouvel échantillon de {len(sample)} articles enregistré (lot {arguments.batch}).")
    if arguments.new_sample and labels_file.exists():
        labels_file.unlink()  # les anciennes étiquettes ne correspondent plus à l'échantillon

    articles = {article["id"]: article for article in fetch_articles(connection, sample)}
    if arguments.review:
        review(sample, articles, arguments.review, labels_file)
        return 0
    labels = load_labels(labels_file)
    print(__doc__.split("Lots :")[0])
    if not first:
        print(f"LOT {arguments.batch} : répondez d'après le titre et la description, sans regarder les choix de l'IA. Critère strict pour « d » :\n"
              "dans le briefing d'une journée ORDINAIRE, où il n'y a de place que pour une dizaine d'articles au total.\n")
    print(f"{len(labels)}/{len(sample)} déjà étiquetés.")

    index = 0
    while index < len(sample):
        article_id = sample[index]
        article = articles.get(article_id)
        if article is None or (article_id in labels):
            index += 1
            continue
        show(index + 1, len(sample), article, None)
        try:
            answer = input("\n[n/r/d/s/u/q] > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if answer == "q":
            break
        if answer == "s":
            index += 1
        elif answer == "u":
            previous = [i for i in range(index) if sample[i] in labels]
            if previous:
                index = previous[-1]
                remove_label(labels_file, sample[index])
                labels = load_labels(labels_file)
        elif answer in ("n", "r", "d"):
            save_label(labels_file, article_id, answer)
            labels = load_labels(labels_file)
            index += 1
        else:
            print("Réponse non reconnue : n, r, d, s, u ou q.")

    counts = {key: sum(1 for v in labels.values() if v == key) for key in "nrd"}
    print(f"\n{len(labels)}/{len(sample)} étiquetés : {counts['n']} non, {counts['r']} pertinents, {counts['d']} importants.")
    print("Reprise possible avec la même commande.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
