"""Inter-process file lock shared between the API (PipelineManager) and the scheduled job (daily_job.py)."""
from __future__ import annotations

import fcntl
from pathlib import Path
from typing import IO


class PipelineFileLock:
    """Non-blocking lock (``fcntl.flock``) backed by ``daily_job.lock`` next to the SQLite database."""

    def __init__(self, db_path: Path | str) -> None:
        self._in_memory = str(db_path) == ":memory:"
        self._lock_path = Path(db_path).parent / "daily_job.lock"
        self._handle: IO[str] | None = None

    def acquire(self) -> bool:
        if self._in_memory:
            return True
        if self._handle is not None:
            return False
        self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = self._lock_path.open("w", encoding="utf-8")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            return False
        except BaseException:
            handle.close()
            raise
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is None:
            return
        try:
            fcntl.flock(self._handle, fcntl.LOCK_UN)
        finally:
            self._handle.close()
            self._handle = None
