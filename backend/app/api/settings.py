"""Routes Réglages : lecture et mise à jour du profil éditorial, des seuils et de l'export iCloud."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request

from app.api.deps import DB
from app.api.models import SettingsOut, SettingsPut
from app.core.config import CONFIG_DIR, resolve_path, save_local_settings
from app.selection.thresholds import apply_thresholds, thresholds_from

router = APIRouter(prefix="/api/settings", tags=["reglages"])


def _config_dir(request: Request) -> Path:
    return getattr(request.app.state, "config_dir", CONFIG_DIR)


def _profile_path(request: Request) -> Path:
    settings = request.app.state.settings
    return resolve_path(settings["ai"]["profile"])


def _read_settings_out(request: Request) -> dict:
    settings = request.app.state.settings
    profile_path = _profile_path(request)
    profile = profile_path.read_text(encoding="utf-8") if profile_path.is_file() else ""
    sel = settings["selection"]
    daily = settings["daily"]
    return {
        "profile": profile,
        "relevance_min_for_discover": sel["relevance_min_for_discover"],
        "importance_min_for_daily": sel["importance_min_for_daily"],
        "max_world": daily["max_world"],
        "max_physics_mathematics": daily["max_physics_mathematics"],
        "max_scientific_breakthroughs": daily["max_scientific_breakthroughs"],
        "max_something_different": daily["max_something_different"],
        "icloud_dir": settings["export"]["icloud_dir"],
    }


@router.get("", response_model=SettingsOut, summary="Réglages et profil éditorial")
def get_settings(request: Request) -> dict:
    return _read_settings_out(request)


@router.put("", response_model=SettingsOut, summary="Enregistrer les réglages dans settings.local.toml et profile.md")
def put_settings(body: SettingsPut, request: Request, db: DB) -> dict:
    settings = request.app.state.settings
    if body.profile is not None:
        profile_path = _profile_path(request)
        profile_path.parent.mkdir(parents=True, exist_ok=True)
        profile_path.write_text(body.profile, encoding="utf-8")

    patch: dict[str, dict] = {}
    if body.relevance_min_for_discover is not None:
        patch.setdefault("selection", {})["relevance_min_for_discover"] = body.relevance_min_for_discover
    if body.importance_min_for_daily is not None:
        patch.setdefault("selection", {})["importance_min_for_daily"] = body.importance_min_for_daily
    for key in ("max_world", "max_physics_mathematics", "max_scientific_breakthroughs", "max_something_different"):
        value = getattr(body, key)
        if value is not None:
            patch.setdefault("daily", {})[key] = value
    if body.icloud_dir is not None:
        patch.setdefault("export", {})["icloud_dir"] = body.icloud_dir.strip()

    if patch:
        save_local_settings(patch, _config_dir(request))
        for section, values in patch.items():
            settings[section] = {**settings[section], **values}
        if "selection" in patch:
            apply_thresholds(db, *thresholds_from(settings))

    return _read_settings_out(request)
