"""Configuration loading (config/settings.toml + local override).

Principle: ``settings.toml`` is tracked with defaults; personal settings (iCloud path,
model, etc.) go in ``config/settings.local.toml``, which is gitignored. The local file
is deep-merged on top of the base file.
"""
from __future__ import annotations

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


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    raise TypeError(f"unsupported TOML type: {type(value).__name__}")


def save_local_settings(override: dict[str, Any], config_dir: Path = CONFIG_DIR) -> dict[str, Any]:
    """Merge ``override`` into ``config/settings.local.toml`` and write the file."""
    local_file = config_dir / "settings.local.toml"
    current = _read_toml(local_file) if local_file.exists() else {}
    merged = _deep_merge(current, override)

    lines = ["# Personal settings for DAILY (ignored by git).\n"]
    for key, val in merged.items():
        if not isinstance(val, dict):
            lines.append(f"{key} = {_toml_value(val)}\n")
    for section, table in merged.items():
        if isinstance(table, dict):
            lines.append(f"\n[{section}]\n")
            for key, val in table.items():
                lines.append(f"{key} = {_toml_value(val)}\n")
    local_file.parent.mkdir(parents=True, exist_ok=True)
    local_file.write_text("".join(lines), encoding="utf-8")
    return merged
