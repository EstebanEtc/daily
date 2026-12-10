"""Chargement de la configuration (config/settings.toml + surcharge locale).

Principe : ``settings.toml`` est versionné avec des valeurs par défaut ; vos réglages
personnels (chemin iCloud, modèle...) vont dans ``config/settings.local.toml``, ignoré
par git. Le fichier local est fusionné par-dessus le fichier de base.
"""
from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

# backend/app/core/config.py -> racine du dépôt = 4 niveaux au-dessus
PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = PROJECT_ROOT / "config"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Fusionne ``override`` dans ``base`` récursivement (retourne un nouveau dict)."""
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
    """Retourne les réglages fusionnés (base + éventuelle surcharge locale)."""
    settings = _read_toml(config_dir / "settings.toml")
    local_file = config_dir / "settings.local.toml"
    if local_file.exists():
        settings = _deep_merge(settings, _read_toml(local_file))
    return settings


def load_categories(config_dir: Path = CONFIG_DIR) -> list[dict[str, Any]]:
    """Retourne la liste des catégories définies dans categories.toml."""
    return _read_toml(config_dir / "categories.toml")["categories"]


def load_sources(config_dir: Path = CONFIG_DIR) -> dict[str, Any]:
    """Retourne ``{"folders": [...], "sources": [...]}`` depuis sources.toml."""
    data = _read_toml(config_dir / "sources.toml")
    return {"folders": data.get("folders", []), "sources": data.get("sources", [])}


def resolve_path(value: str, project_root: Path = PROJECT_ROOT) -> Path:
    """Résout un chemin de config : ``~`` développé, relatif => depuis la racine du projet."""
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
    raise TypeError(f"type TOML non supporté : {type(value).__name__}")


def save_local_settings(override: dict[str, Any], config_dir: Path = CONFIG_DIR) -> dict[str, Any]:
    """Fusionne ``override`` dans ``config/settings.local.toml`` et écrit le fichier."""
    local_file = config_dir / "settings.local.toml"
    current = _read_toml(local_file) if local_file.exists() else {}
    merged = _deep_merge(current, override)

    lines = ["# Réglages personnels de DAILY (ignoré par git).\n"]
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
