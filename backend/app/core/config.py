"""Configuration loading (config/settings.toml + local override).

Principle: ``settings.toml`` is tracked with defaults; personal settings (iCloud path,
model, etc.) go in ``config/settings.local.toml``, which is gitignored. The local file
is deep-merged on top of the base file.
"""
from __future__ import annotations

import os
import re
import tempfile
import threading
import tomllib
from pathlib import Path
from typing import Any

# backend/app/core/config.py -> repository root = 4 levels up
PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = PROJECT_ROOT / "config"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` into ``base`` (returns a new dict)."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def load_settings(config_dir: Path = CONFIG_DIR) -> dict[str, Any]:
    """Return the merged settings (base + optional local override)."""
    settings = _read_toml(config_dir / "settings.toml")
    if config_dir == CONFIG_DIR and os.environ.get("DAILY_IGNORE_LOCAL_SETTINGS") == "1":
        return settings
    local_file = config_dir / "settings.local.toml"
    if local_file.exists():
        settings = _deep_merge(settings, _read_toml(local_file))
    return settings


def load_categories(config_dir: Path = CONFIG_DIR) -> list[dict[str, Any]]:
    """Return the list of categories defined in categories.toml."""
    return _read_toml(config_dir / "categories.toml")["categories"]


def load_sources(config_dir: Path = CONFIG_DIR) -> dict[str, Any]:
    """Return ``{"folders": [...], "sources": [...]}`` from sources.toml."""
    data = _read_toml(config_dir / "sources.toml")
    return {"folders": data.get("folders", []), "sources": data.get("sources", [])}


def resolve_path(value: str, project_root: Path = PROJECT_ROOT) -> Path:
    """Resolve a config path: expand ``~``, and treat relative paths as relative to the project root."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else project_root / path


_TOML_ESCAPES = {
    "\\": "\\\\",
    '"': '\\"',
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}
_BARE_TOML_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
_SETTINGS_LOCK = threading.Lock()


def _escape_toml_string(value: str) -> str:
    parts: list[str] = []
    for ch in value:
        if ch in _TOML_ESCAPES:
            parts.append(_TOML_ESCAPES[ch])
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            parts.append(f"\\u{ord(ch):04x}")
        else:
            parts.append(ch)
    return "".join(parts)


def _toml_key(key: str) -> str:
    return key if _BARE_TOML_KEY.match(key) else f'"{_escape_toml_string(key)}"'


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return f'"{_escape_toml_string(value)}"'
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    raise TypeError(f"unsupported TOML type: {type(value).__name__}")


def _emit_table(lines: list[str], table: dict[str, Any], prefix: tuple[str, ...] = ()) -> None:
    scalars = [(k, v) for k, v in table.items() if not isinstance(v, dict)]
    nested = [(k, v) for k, v in table.items() if isinstance(v, dict)]
    if prefix and (scalars or not nested):
        header = ".".join(_toml_key(part) for part in prefix)
        lines.append(f"\n[{header}]\n")
    for key, val in scalars:
        lines.append(f"{_toml_key(key)} = {_toml_value(val)}\n")
    for key, val in nested:
        _emit_table(lines, val, prefix + (key,))


def save_local_settings(override: dict[str, Any], config_dir: Path = CONFIG_DIR) -> dict[str, Any]:
    """Merge ``override`` into ``config/settings.local.toml`` and write the file atomically."""
    local_file = config_dir / "settings.local.toml"
    with _SETTINGS_LOCK:
        current = _read_toml(local_file) if local_file.exists() else {}
        merged = _deep_merge(current, override)

        lines = ["# Personal settings for DAILY (ignored by git).\n"]
        _emit_table(lines, merged)
        content = "".join(lines)

        local_file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{local_file.name}.", dir=local_file.parent)
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
            os.replace(tmp_path, local_file)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
        return merged
