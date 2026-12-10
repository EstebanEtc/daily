"""L'interface (TypeScript) et l'API (Python) doivent rester d'accord : ce test échoue dès qu'ils divergent."""
import inspect
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api import articles, models
from app.main import create_app

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"
TYPES = (FRONTEND / "api" / "types.ts").read_text(encoding="utf-8")
CLIENT = (FRONTEND / "api" / "client.ts").read_text(encoding="utf-8")


def ts_interfaces() -> dict[str, tuple[set[str], str | None]]:
    found = {}
    for name, parent, body in re.findall(r"export interface (\w+)(?: extends (\w+))? \{(.*?)\n\}", TYPES, re.S):
        found[name] = (set(re.findall(r"^\s{2}(\w+)\??:", body, re.M)), parent or None)
    return found


def ts_fields(name: str, interfaces: dict) -> set[str]:
    fields, parent = interfaces[name]
    return fields | (ts_fields(parent, interfaces) if parent else set())


PYDANTIC_MODELS = {
    name: model for name, model in vars(models).items()
    if inspect.isclass(model) and issubclass(model, BaseModel) and model is not BaseModel and model.__module__ == models.__name__
}


@pytest.mark.parametrize("name", sorted(PYDANTIC_MODELS))
def test_every_api_model_has_an_identical_typescript_interface(name):
    interfaces = ts_interfaces()
    assert name in interfaces, f"types.ts ne déclare pas l'interface {name}"
    assert ts_fields(name, interfaces) == set(PYDANTIC_MODELS[name].model_fields), f"champs différents pour {name}"


def test_no_orphan_typescript_interface():
    assert set(ts_interfaces()) == set(PYDANTIC_MODELS)


def test_period_values_match():
    declared = set(re.search(r'export type Period = ([^;]+);', TYPES).group(1).replace('"', "").replace(" ", "").split("|"))
    assert declared == set(articles._PERIODS)


def test_every_endpoint_called_by_the_client_exists_with_the_same_method(tmp_path):
    with TestClient(create_app(db_path=tmp_path / "c.db"), base_url="http://127.0.0.1") as client:
        spec = client.get("/openapi.json").json()["paths"]
    api = {(re.sub(r"\{[^}]+\}", "{}", path), method.upper()) for path, methods in spec.items() for method in methods}

    # Chemin = segments de mots ou paramètres ${nom} ; s'arrête avant un éventuel « ?... » ou une condition ${a ? b : c}.
    segment = r"(?:[\w-]+|\$\{\w+\})"
    calls = re.findall(rf'request<[^>]*>\(\s*"(GET|POST|PUT|PATCH|DELETE)",\s*[`"](/api/{segment}(?:/{segment})*)', CLIENT)
    assert len(calls) >= 25
    for method, path in calls:
        assert (re.sub(r"\$\{[^}]+\}", "{}", path), method) in api, f"{method} {path} n'existe pas dans l'API"
    assert ("/api/articles", "GET") in api and "articlesPath" in CLIENT          # route construite dynamiquement
    called = {(re.sub(r"\$\{[^}]+\}", "{}", path), method) for method, path in calls} | {("/api/articles", "GET")}
    assert api - called == set() or {p for p, _ in api - called} <= {"/api/runs/latest", "/api/daily/issues/{}/html"}, (
        f"routes non utilisées : {api - called}"
    )
