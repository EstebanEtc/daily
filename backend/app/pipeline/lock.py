"""Inter-process file lock shared between the API (PipelineManager) and the scheduled job (daily_job.py)."""
from __future__ import annotations

from pathlib import Path
from typing import IO

try:
    import fcntl
except ImportError:
    fcntl = None

try:
    import msvcrt
except ImportError:
    msvcrt = None


class PipelineFileLock:
    """Non-blocking cross-platform lock (``fcntl.flock`` on POSIX, ``msvcrt.locking`` on Windows)."""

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
        handle = self._lock_path.open("a+", encoding="utf-8")
        try:
            if fcntl is not None:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif msvcrt is not None:
                handle.seek(0, 2)
                if handle.tell() == 0:
                    handle.write(" ")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                raise RuntimeError("no supported file locking backend on this platform")
        except (BlockingIOError, OSError):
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
            if fcntl is not None:
                fcntl.flock(self._handle, fcntl.LOCK_UN)
            elif msvcrt is not None:
                self._handle.seek(0)
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            self._handle.close()
            self._handle = None
