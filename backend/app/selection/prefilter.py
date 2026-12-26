"""Deterministic prefilter: drops obviously off-topic articles (quizzes, podcasts, newsletters...) before the model.

A rejected article is NEVER deleted: it stays in FEED with the reason visible. Rules are configured in
settings.toml ([prefilter] reject_title_patterns) and apply on the next pass, in both directions.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.collector.normalize import title_key
from app.core.timeutil import ISO_FORMAT


@dataclass(frozen=True)
class Rule:
    label: str          # pattern as written in settings (displayed in the reason)
    key: str            # normalized pattern
    anchored: bool      # True: must start the title


def compile_rules(patterns: list[str]) -> list[Rule]:
    rules = []
    for pattern in patterns:
        anchored = pattern.startswith("^")
        key = title_key(pattern.lstrip("^"))
        if key:
            rules.append(Rule(pattern, key, anchored))
    return rules


def match_title(key: str, rules: list[Rule]) -> Rule | None:
    """First rule matching the normalized title (whole words only: "live" does not match "delivery")."""
    padded = f" {key} "
    for rule in rules:
        if (padded.startswith(f" {rule.key} ") if rule.anchored else f" {rule.key} " in padded):
            return rule
    return None


def freshness_since(settings: dict, now: datetime | None = None) -> str:
    """ISO timestamp before which an article is too old for automatic evaluation."""
    moment = now.astimezone(timezone.utc) if now is not None else datetime.now(timezone.utc)
    return (moment - timedelta(days=settings["prefilter"]["freshness_days"])).strftime(ISO_FORMAT)


@dataclass
class PrefilterStats:
    passed: int = 0
    rejected: int = 0
    changed: int = 0


def apply_prefilter(connection: sqlite3.Connection, settings: dict, now: datetime | None = None) -> PrefilterStats:
    """Apply rules to articles within the freshness window (older articles are left untouched)."""
    rules = compile_rules(settings["prefilter"]["reject_title_patterns"])
    rows = connection.execute(
        "SELECT id, title, title_key, prefilter_status, prefilter_reason FROM articles"
        " WHERE COALESCE(published_at, first_seen_at) >= ?",
        (freshness_since(settings, now),),
    ).fetchall()

    stats = PrefilterStats()
    for row in rows:
        rule = match_title(row["title_key"] or title_key(row["title"]), rules)
        status, reason = ("rejected", f'title contains "{rule.label.lstrip("^")}"') if rule else ("passed", None)
        stats.rejected += status == "rejected"
        stats.passed += status == "passed"
        if (row["prefilter_status"], row["prefilter_reason"]) != (status, reason):
            connection.execute("UPDATE articles SET prefilter_status = ?, prefilter_reason = ? WHERE id = ?", (status, reason, row["id"]))
            stats.changed += 1
    connection.commit()
    return stats
