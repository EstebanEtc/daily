"""SQLite connection helper with the recommended settings for DAILY."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

_WAL_LOCK = threading.Lock()
_WAL_INITIALIZED: set[tuple[str, int]] = set()


def connect(db_path: Path | str, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open a SQLite connection.

    - WAL: concurrent reads (UI) and writes (pipeline) without blocking.
    - foreign_keys: SQLite does not enforce foreign keys without this pragma.
    - busy_timeout: wait 5 s instead of failing if the database is briefly locked.
    - row_factory: access columns by name.
    - check_same_thread=False: for the API, where FastAPI may run the dependency and route
      handler in different threads. Each connection is only used by ONE request at a time
      and never shared across requests.
    """
    is_memory = str(db_path) == ":memory:"
    resolved: Path | None = None
    if not is_memory:
        resolved = Path(db_path).resolve()
        resolved.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, check_same_thread=check_same_thread)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    if resolved is not None:
        key: tuple[str, int] | None = None
        try:
            key = (str(resolved), resolved.stat().st_ino)
        except OSError:
            pass
        if key is None or key not in _WAL_INITIALIZED:
            with _WAL_LOCK:
                if key is None or key not in _WAL_INITIALIZED:
                    connection.execute("PRAGMA journal_mode = WAL")
                    try:
                        _WAL_INITIALIZED.add((str(resolved), resolved.stat().st_ino))
                    except OSError:
                        pass
    return connection
