"""Shared route dependencies: one SQLite connection per request."""
from __future__ import annotations

import sqlite3
from typing import Annotated, Iterator

from fastapi import Depends, Request

from app.db.connection import connect


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    """Open a connection for the request lifetime and close it afterward (never shared across requests)."""
    connection = connect(request.app.state.db_path, check_same_thread=False)
    try:
        yield connection
    finally:
        connection.close()


DB = Annotated[sqlite3.Connection, Depends(get_db)]
