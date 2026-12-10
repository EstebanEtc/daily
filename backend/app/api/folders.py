"""Routes des dossiers : organisation des sources."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException, Response

from app.api.deps import DB
from app.api.models import FolderCreate, FolderOut, FolderPatch
from app.api.queries import unread_by_folder

router = APIRouter(prefix="/api/folders", tags=["dossiers"])

_SELECT = """SELECT f.id, f.name, f.position,
                    (SELECT COUNT(*) FROM sources s WHERE s.folder_id = f.id AND s.archived_at IS NULL) AS source_count
             FROM folders f"""


def _folder(db: sqlite3.Connection, folder_id: int) -> dict:
    row = db.execute(f"{_SELECT} WHERE f.id = ?", (folder_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "dossier introuvable")
    return {**dict(row), "unread_count": unread_by_folder(db).get(folder_id, 0)}


@router.get("", response_model=list[FolderOut], summary="Liste des dossiers")
def list_folders(db: DB) -> list[dict]:
    unread = unread_by_folder(db)
    rows = db.execute(f"{_SELECT} ORDER BY f.position, f.name COLLATE NOCASE").fetchall()
    return [{**dict(row), "unread_count": unread.get(row["id"], 0)} for row in rows]


@router.post("", response_model=FolderOut, status_code=201, summary="Créer un dossier")
def create_folder(body: FolderCreate, db: DB) -> dict:
    position = db.execute("SELECT COALESCE(MAX(position) + 1, 0) FROM folders").fetchone()[0]
    try:
        folder_id = db.execute("INSERT INTO folders (name, position) VALUES (?, ?)", (body.name, position)).lastrowid
    except sqlite3.IntegrityError as error:
        raise HTTPException(409, f"un dossier « {body.name} » existe déjà") from error
    db.commit()
    return _folder(db, folder_id)


@router.patch("/{folder_id}", response_model=FolderOut, summary="Renommer / repositionner un dossier")
def patch_folder(folder_id: int, body: FolderPatch, db: DB) -> dict:
    _folder(db, folder_id)  # 404 si absent
    try:
        if body.name is not None:
            db.execute("UPDATE folders SET name = ? WHERE id = ?", (body.name, folder_id))
        if body.position is not None:
            db.execute("UPDATE folders SET position = ? WHERE id = ?", (body.position, folder_id))
    except sqlite3.IntegrityError as error:
        db.rollback()
        raise HTTPException(409, f"un dossier « {body.name} » existe déjà") from error
    db.commit()
    return _folder(db, folder_id)


@router.delete("/{folder_id}", status_code=204, summary="Supprimer un dossier (les sources deviennent « sans dossier »)")
def delete_folder(folder_id: int, db: DB) -> Response:
    _folder(db, folder_id)
    db.execute("DELETE FROM folders WHERE id = ?", (folder_id,))  # sources.folder_id passe à NULL (ON DELETE SET NULL)
    db.commit()
    return Response(status_code=204)
