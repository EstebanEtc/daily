"""Échantillon d'articles et étiquettes de l'utilisateur (jeu de référence).

Fichiers (dans data/benchmark/, ignorés par git) :
- sample.json : liste d'identifiants d'articles, fixée une fois pour que tous les modèles soient
  comparés sur exactement les mêmes articles ;
- labels.json : {"id": "n" | "r" | "d"} ; « n » = pas pour moi, « r » = pertinent (DISCOVER seulement),
  « d » = à lire dans le briefing du matin (DAILY).
"""
from __future__ import annotations

import json
import os
import random
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.core.timeutil import ISO_FORMAT

VALID_LABELS = ("n", "r", "d")


def batch_files(bench_dir: Path, batch: int = 1) -> tuple[Path, Path]:
    """Fichiers (échantillon, étiquettes) d'un lot. Le lot 1 garde les noms historiques (phase 2b)."""
    if batch < 1:
        raise ValueError("le numéro de lot commence à 1")
    suffix = "" if batch == 1 else f"_b{batch}"
    return bench_dir / f"sample{suffix}.json", bench_dir / f"labels{suffix}.json"


def load_all_labels(bench_dir: Path) -> dict[int, str]:
    """Étiquettes de TOUS les lots existants, fusionnées (un article n'est normalement que dans un seul lot)."""
    labels: dict[int, str] = {}
    for batch in range(1, 10):
        labels.update(load_labels(batch_files(bench_dir, batch)[1]))
    return labels


def load_all_samples(bench_dir: Path) -> set[int]:
    """Identifiants de tous les échantillons déjà tirés (pour qu'un nouveau lot n'en reprenne aucun)."""
    return {article_id for batch in range(1, 10) for article_id in (load_sample(batch_files(bench_dir, batch)[0]) or [])}


def select_sample(
    connection: sqlite3.Connection,
    count: int,
    days: int,
    seed: int = 42,
    now: datetime | None = None,
    exclude: set[int] | frozenset[int] = frozenset(),
) -> list[int]:
    """Choisit ``count`` articles récents, un tour de rôle par source (reproductible).

    Seuls les articles représentants (pas les doublons) et datés des ``days`` derniers jours sont retenus.
    Le tour de rôle évite qu'une source très prolifique (Nature, Physics World) domine l'échantillon.
    """
    reference = now or datetime.now(timezone.utc)
    since = (reference - timedelta(days=days)).strftime(ISO_FORMAT)
    rows = connection.execute(
        """
        SELECT a.id AS article_id, MIN(x.source_id) AS source_id
        FROM articles a
        JOIN v_article_representative v ON v.article_id = a.id
        JOIN article_sources x ON x.article_id = a.id
        WHERE a.published_at >= ?
        GROUP BY a.id
        ORDER BY a.id
        """,
        (since,),
    ).fetchall()

    by_source: dict[int, list[int]] = {}
    for row in rows:
        if row["article_id"] in exclude:
            continue
        by_source.setdefault(row["source_id"], []).append(row["article_id"])
    generator = random.Random(seed)
    queues = [generator.sample(ids, len(ids)) for _, ids in sorted(by_source.items())]

    chosen: list[int] = []
    while queues and len(chosen) < count:
        for queue in list(queues):
            chosen.append(queue.pop())
            if not queue:
                queues.remove(queue)
            if len(chosen) == count:
                break
    return chosen


def review_queue(sample: list[int], labels: dict[int, str], letter: str) -> list[int]:
    """Articles de l'échantillon (dans l'ordre) actuellement étiquetés ``letter``, à réexaminer."""
    return [article_id for article_id in sample if labels.get(article_id) == letter]


def fetch_articles(connection: sqlite3.Connection, article_ids: list[int]) -> list[dict]:
    """Articles (champs utiles à l'évaluation) dans l'ordre demandé ; source = la première qui l'a publié."""
    articles = []
    for article_id in article_ids:
        row = connection.execute(
            """
            SELECT a.id, a.title, a.description, a.published_at, a.language, s.name AS source_name
            FROM articles a
            JOIN article_sources x ON x.article_id = a.id AND x.source_id = (
                SELECT MIN(source_id) FROM article_sources WHERE article_id = a.id)
            JOIN sources s ON s.id = x.source_id
            WHERE a.id = ?
            """,
            (article_id,),
        ).fetchone()
        if row is not None:
            articles.append(dict(row))
    return articles


# ---------------------------------------------------------------- fichiers JSON


def _write_json(path: Path, data: object) -> None:
    """Écriture atomique : un Ctrl-C ne peut pas laisser un fichier à moitié écrit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def load_sample(path: Path) -> list[int] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def save_sample(path: Path, article_ids: list[int]) -> None:
    _write_json(path, article_ids)


def load_labels(path: Path) -> dict[int, str]:
    if not path.exists():
        return {}
    return {int(key): value for key, value in json.loads(path.read_text(encoding="utf-8")).items()}


def save_label(path: Path, article_id: int, label: str) -> None:
    if label not in VALID_LABELS:
        raise ValueError(f"étiquette invalide : {label!r} (attendu : {', '.join(VALID_LABELS)})")
    labels = load_labels(path)
    labels[article_id] = label
    _write_json(path, {str(key): value for key, value in labels.items()})


def remove_label(path: Path, article_id: int) -> None:
    labels = load_labels(path)
    if labels.pop(article_id, None) is not None:
        _write_json(path, {str(key): value for key, value in labels.items()})
