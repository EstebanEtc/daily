"""UTC timestamps in the ISO-8601 format used throughout the database (``2026-11-22T07:30:00Z``)."""
from __future__ import annotations

from datetime import datetime, timezone

ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime(ISO_FORMAT)


def parse_iso(value: str) -> datetime:
    """Convert a database timestamp to a UTC datetime (raises ValueError on unknown format)."""
    return datetime.strptime(value, ISO_FORMAT).replace(tzinfo=timezone.utc)
