"""Export DAILY issues to a configurable iCloud Drive folder."""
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
    """Return the configured iCloud folder, or ``None`` if ``[export] icloud_dir`` is empty."""
    raw = str(settings.get("export", {}).get("icloud_dir") or "").strip()
    return resolve_path(raw) if raw else None


def _is_safe_filename(name: str) -> bool:
    """Return True only for a plain single-segment filename (no traversal or path separators)."""
    return bool(name) and Path(name).name == name and name not in (".", "..") and "/" not in name and "\\" not in name


def _atomic_copy(src: Path, dst: Path) -> None:
    """Copy ``src`` to ``dst`` via a temporary file in the target folder (avoids partial sync)."""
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
    """Copy an issue HTML file and ``index.html`` to ``icloud_dir``. Never raises I/O errors."""
    target_dir = configured_icloud_dir(settings)
    if target_dir is None:
        return ExportOutcome(configured=False, exported=False, exported_path=None, error=None)

    row = connection.execute("SELECT html_path FROM daily_issues WHERE id = ?", (issue_id,)).fetchone()
    if row is None or not row["html_path"]:
        return ExportOutcome(configured=True, exported=False, exported_path=None, error="HTML file missing")

    filename = row["html_path"]
    if not _is_safe_filename(filename):
        return ExportOutcome(configured=True, exported=False, exported_path=None, error=f"invalid filename: {filename}")
    src_dir = archive_dir or resolve_path(settings["paths"]["archive_dir"])
    src_root = src_dir.resolve()
    target_root = target_dir.resolve()
    src_file = src_dir / filename
    dst_file = target_dir / filename
    if not src_file.resolve().is_relative_to(src_root) or not dst_file.resolve().is_relative_to(target_root):
        return ExportOutcome(configured=True, exported=False, exported_path=None, error=f"invalid path: {filename}")
    if not src_file.is_file():
        return ExportOutcome(configured=True, exported=False, exported_path=None, error=f"local file not found: {filename}")

    try:
        _atomic_copy(src_file, dst_file)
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
    """Sync all archived issues and ``index.html`` to ``icloud_dir``."""
    target_dir = configured_icloud_dir(settings)
    if target_dir is None:
        return 0, "iCloud folder not configured ([export] icloud_dir is empty)"

    src_dir = archive_dir or resolve_path(settings["paths"]["archive_dir"])
    src_root = src_dir.resolve()
    target_root = target_dir.resolve()
    rows = connection.execute(
        "SELECT id, html_path FROM daily_issues WHERE html_path IS NOT NULL ORDER BY issue_date DESC, revision DESC"
    ).fetchall()

    copied = 0
    try:
        for row in rows:
            filename = row["html_path"]
            if not _is_safe_filename(filename):
                continue
            src_file = src_dir / filename
            dst_file = target_dir / filename
            if not src_file.resolve().is_relative_to(src_root) or not dst_file.resolve().is_relative_to(target_root):
                continue
            if not src_file.is_file():
                continue
            _atomic_copy(src_file, dst_file)
            connection.execute("UPDATE daily_issues SET exported_path = ? WHERE id = ?", (filename, row["id"]))
            copied += 1
        index_file = src_dir / "index.html"
        if index_file.is_file():
            _atomic_copy(index_file, target_dir / "index.html")
        connection.commit()
    except OSError as error:
        connection.rollback()
        return copied, str(error)

    return copied, None
