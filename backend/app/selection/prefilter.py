"""Préfiltre déterministe : écarte avant le modèle les articles manifestement hors sujet (quiz, podcast, newsletter...).

Un article écarté n'est JAMAIS supprimé : il reste dans FEED, avec la raison visible. Les règles se modifient dans
settings.toml ([prefilter] reject_title_patterns) et s'appliquent au passage suivant, dans les deux sens.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.collector.normalize import title_key
from app.core.timeutil import ISO_FORMAT


@dataclass(frozen=True)
class Rule:
    label: str          # motif tel qu'écrit dans les réglages (affiché dans la raison)
    key: str            # motif normalisé
    anchored: bool      # True : doit commencer le titre


def compile_rules(patterns: list[str]) -> list[Rule]:
    rules = []
    for pattern in patterns:
        anchored = pattern.startswith("^")
        key = title_key(pattern.lstrip("^"))
        if key:
            rules.append(Rule(pattern, key, anchored))
    return rules


def match_title(key: str, rules: list[Rule]) -> Rule | None:
    """Première règle qui s'applique au titre normalisé (par mots entiers : « live » ne touche pas « delivery »)."""
    padded = f" {key} "
    for rule in rules:
        if (padded.startswith(f" {rule.key} ") if rule.anchored else f" {rule.key} " in padded):
            return rule
    return None


def freshness_since(settings: dict, now: datetime | None = None) -> str:
    """Date ISO avant laquelle un article est trop ancien pour être évalué automatiquement."""
    moment = now or datetime.now(timezone.utc)
    return (moment - timedelta(days=settings["prefilter"]["freshness_days"])).strftime(ISO_FORMAT)


@dataclass
class PrefilterStats:
    passed: int = 0
    rejected: int = 0
    changed: int = 0


def apply_prefilter(connection: sqlite3.Connection, settings: dict, now: datetime | None = None) -> PrefilterStats:
    """Applique les règles aux articles de la fenêtre de fraîcheur (les plus anciens ne sont pas touchés)."""
    rules = compile_rules(settings["prefilter"]["reject_title_patterns"])
    rows = connection.execute(
        "SELECT id, title, title_key, prefilter_status, prefilter_reason FROM articles"
        " WHERE COALESCE(published_at, first_seen_at) >= ?",
        (freshness_since(settings, now),),
    ).fetchall()

    stats = PrefilterStats()
    for row in rows:
        rule = match_title(row["title_key"] or title_key(row["title"]), rules)
        status, reason = ("rejected", f"titre contenant « {rule.label.lstrip('^')} »") if rule else ("passed", None)
        stats.rejected += status == "rejected"
        stats.passed += status == "passed"
        if (row["prefilter_status"], row["prefilter_reason"]) != (status, reason):
            connection.execute("UPDATE articles SET prefilter_status = ?, prefilter_reason = ? WHERE id = ?", (status, reason, row["id"]))
            stats.changed += 1
    connection.commit()
    return stats
