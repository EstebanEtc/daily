from app.core.config import CONFIG_DIR, _deep_merge, _read_toml, load_categories, load_settings, resolve_path

VALID_SECTIONS = {"world", "physics_mathematics", "scientific_breakthroughs", "something_different", None}


def test_settings_have_expected_sections():
    defaults = _read_toml(CONFIG_DIR / "settings.toml")
    assert defaults["export"]["icloud_dir"] == ""      # non supposé dans la config par défaut : à configurer en local
    settings = load_settings()
    for section in ("paths", "export", "server", "collector", "ollama", "selection", "daily", "dedup"):
        assert section in settings
    assert settings["server"]["host"] == "127.0.0.1"  # jamais exposé sur le réseau


def test_local_settings_override_defaults(tmp_path):
    (tmp_path / "settings.toml").write_text('[ollama]\nmodel = "a"\nnum_ctx = 4096\n')
    (tmp_path / "settings.local.toml").write_text('[ollama]\nmodel = "b"\n')
    settings = load_settings(tmp_path)
    assert settings["ollama"] == {"model": "b", "num_ctx": 4096}


def test_deep_merge_does_not_mutate_inputs():
    base = {"a": {"x": 1}}
    merged = _deep_merge(base, {"a": {"y": 2}})
    assert merged == {"a": {"x": 1, "y": 2}} and base == {"a": {"x": 1}}


def test_categories_are_valid_and_unique():
    categories = load_categories()
    keys = [category["key"] for category in categories]
    assert len(keys) == len(set(keys))
    assert all(category.get("daily_section") in VALID_SECTIONS for category in categories)
    assert {category["daily_section"] for category in categories if category.get("daily_section")} == {
        "world", "physics_mathematics", "scientific_breakthroughs", "something_different"
    }


def test_resolve_path(tmp_path):
    assert resolve_path("data/x.db", tmp_path) == tmp_path / "data/x.db"
    assert resolve_path("/abs/x.db", tmp_path).is_absolute()
