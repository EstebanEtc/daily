"""Export des journaux DAILY vers un dossier iCloud Drive configurable."""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.core.config import resolve_path


@dataclass(frozen=True)
class ExportOutcome:
    configured: bool
    exported: bool
    exported_path: str | None
    error: str | None


def configured_icloud_dir(settings: dict) -> Path | None:
    """Retourne le dossier iCloud configuré, ou ``None`` si ``[export] icloud_dir`` est vide."""
    raw = str(settings.get("export", {}).get("icloud_dir") or "").strip()
    return resolve_path(raw) if raw else None


def _atomic_copy(src: Path, dst: Path) -> None:
    """Copie ``src`` vers ``dst`` via un fichier temporaire dans le dossier cible (évite la synchro partielle)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", dir=dst.parent)
    tmp_path = Path(tmp_name)
    try:
        os.close(fd)
        shutil.copyfile(src, tmp_path)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, dst)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def export_issue_to_icloud(
    connection: sqlite3.Connection,
    issue_id: int,
    settings: dict,
    *,
    archive_dir: Path | None = None,
) -> ExportOutcome:
    """Copie le HTML d'un numéro et ``index.html`` vers ``icloud_dir``. Ne lève pas d'erreur E/S."""
    target_dir = configured_icloud_dir(settings)
    if target_dir is None:
        return ExportOutcome(configured=False, exported=False, exported_path=None, error=None)

    row = connection.execute("SELECT html_path FROM daily_issues WHERE id = ?", (issue_id,)).fetchone()
    if row is None or not row["html_path"]:
        return ExportOutcome(configured=True, exported=False, exported_path=None, error="fichier HTML absent")

    filename = row["html_path"]
    src_dir = archive_dir or resolve_path(settings["paths"]["archive_dir"])
    src_file = src_dir / filename
    if not src_file.is_file():
        return ExportOutcome(configured=True, exported=False, exported_path=None, error=f"fichier local introuvable : {filename}")

    try:
        _atomic_copy(src_file, target_dir / filename)
        index_file = src_dir / "index.html"
        if index_file.is_file():
            _atomic_copy(index_file, target_dir / "index.html")
    except OSError as error:
        return ExportOutcome(configured=True, exported=False, exported_path=None, error=str(error))

    connection.execute("UPDATE daily_issues SET exported_path = ? WHERE id = ?", (filename, issue_id))
    connection.commit()
    return ExportOutcome(configured=True, exported=True, exported_path=filename, error=None)


def export_all_to_icloud(
    connection: sqlite3.Connection,
    settings: dict,
    *,
    archive_dir: Path | None = None,
) -> tuple[int, str | None]:
    """Synchronise tous les numéros archivés et ``index.html`` vers ``icloud_dir``."""
    target_dir = configured_icloud_dir(settings)
    if target_dir is None:
        return 0, "dossier iCloud non configuré ([export] icloud_dir vide)"

    src_dir = archive_dir or resolve_path(settings["paths"]["archive_dir"])
    rows = connection.execute(
        "SELECT id, html_path FROM daily_issues WHERE html_path IS NOT NULL ORDER BY issue_date DESC, revision DESC"
    ).fetchall()

    copied = 0
    try:
        for row in rows:
            src_file = src_dir / row["html_path"]
            if not src_file.is_file():
                continue
            _atomic_copy(src_file, target_dir / row["html_path"])
            connection.execute("UPDATE daily_issues SET exported_path = ? WHERE id = ?", (row["html_path"], row["id"]))
            copied += 1
        index_file = src_dir / "index.html"
        if index_file.is_file():
            _atomic_copy(index_file, target_dir / "index.html")
        connection.commit()
    except OSError as error:
        connection.rollback()
        return copied, str(error)

    return copied, None
