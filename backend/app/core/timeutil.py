"""Dates en UTC au format ISO-8601 utilisé partout dans la base (``2026-11-22T07:30:00Z``)."""
from __future__ import annotations

from datetime import datetime, timezone

ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime(ISO_FORMAT)


def parse_iso(value: str) -> datetime:
    """Convertit une date de la base en datetime UTC (lève ValueError si le format est inconnu)."""
    return datetime.strptime(value, ISO_FORMAT).replace(tzinfo=timezone.utc)
