"""Dépendances communes des routes : une connexion SQLite par requête."""
from __future__ import annotations

import sqlite3
from typing import Annotated, Iterator

from fastapi import Depends, Request

from app.db.connection import connect


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    """Ouvre une connexion pour la durée de la requête, puis la ferme (jamais partagée entre requêtes)."""
    connection = connect(request.app.state.db_path, check_same_thread=False)
    try:
        yield connection
    finally:
        connection.close()


DB = Annotated[sqlite3.Connection, Depends(get_db)]
