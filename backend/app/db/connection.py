"""SQLite connection helper with the recommended settings for DAILY."""
from __future__ import annotations

import sqlite3
from pathlib import Path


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
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, check_same_thread=check_same_thread)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    if str(db_path) != ":memory:":
        connection.execute("PRAGMA journal_mode = WAL")
    return connection
