"""Settings routes: read and update editorial profile, selection thresholds, Ollama model, and export folder."""
from __future__ import annotations

from contextlib import suppress
import os
from pathlib import Path
import tempfile

from fastapi import APIRouter, Request

from app.api.deps import DB
from app.api.models import SettingsOut, SettingsPut
from app.core.config import CONFIG_DIR, resolve_path, save_local_settings
from app.selection.thresholds import apply_thresholds, thresholds_from

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _config_dir(request: Request) -> Path:
    return getattr(request.app.state, "config_dir", CONFIG_DIR)


def _profile_path(request: Request) -> Path:
    settings = request.app.state.settings
    return resolve_path(settings["ai"]["profile"])


def _available_models(request: Request) -> list[str]:
    factory = getattr(request.app.state, "llm_provider_factory", None)
    if factory is None:
        return []
    try:
        provider = factory()
        if hasattr(provider, "list_models"):
            models = provider.list_models()
            if isinstance(models, list):
                return [m for m in models if isinstance(m, str)]
    except Exception:
        return []
    return []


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
        "ollama_model": settings["ollama"]["model"],
        "available_models": _available_models(request),
    }


@router.get("", response_model=SettingsOut, summary="Settings and editorial profile")
def get_settings(request: Request) -> dict:
    return _read_settings_out(request)


@router.put("", response_model=SettingsOut, summary="Save settings to settings.local.toml and profile.md")
def put_settings(body: SettingsPut, request: Request, db: DB) -> dict:
    settings = request.app.state.settings
    if body.profile is not None:
        profile_path = _profile_path(request)
        profile_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=profile_path.parent, prefix=".profile-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(body.profile)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, profile_path)
        except BaseException:
            with suppress(OSError):
                os.unlink(tmp_name)
            raise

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
    if body.ollama_model is not None:
        patch.setdefault("ollama", {})["model"] = body.ollama_model.strip()

    if patch:
        save_local_settings(patch, _config_dir(request))
        for section, values in patch.items():
            settings[section] = {**settings[section], **values}
        if "selection" in patch:
            apply_thresholds(db, *thresholds_from(settings))
        if "ollama" in patch:
            factory = getattr(request.app.state, "llm_provider_factory", None)
            if factory is not None:
                try:
                    provider = factory()
                    if hasattr(provider, "model"):
                        provider.model = patch["ollama"]["model"]
                except Exception:
                    pass

    return _read_settings_out(request)
