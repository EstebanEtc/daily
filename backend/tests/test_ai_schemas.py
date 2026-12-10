import json

import pytest

from app.ai.schemas import EvaluationError, evaluation_json_schema, parse_evaluation

CATEGORIES = {"quantum_physics", "economy", "other"}
GOOD = {
    "category": "economy", "reason": "Accord commercial majeur entre deux blocs.",
    "relevance_score": 8, "importance_score": 6, "relevant": True, "daily": False,
}


def parse(data, **kwargs):
    return parse_evaluation(json.dumps(data), CATEGORIES, **kwargs)


def test_valid_evaluation_is_accepted():
    evaluation = parse(GOOD)
    assert (evaluation.category, evaluation.relevance_score, evaluation.daily) == ("economy", 8, False)


@pytest.mark.parametrize(
    "change",
    [
        {"relevance_score": "8"},          # pas de conversion de types
        {"relevance_score": True},         # un booléen n'est pas un entier
        {"relevance_score": 11},           # hors échelle
        {"importance_score": -1},
        {"category": "sport"},             # catégorie inconnue
        {"relevant": 1},                   # un entier n'est pas un booléen
        {"reason": ""},
        {"reason": "x" * 401},
        {"unexpected": "champ en trop"},
    ],
)
def test_invalid_evaluations_are_rejected(change):
    with pytest.raises(EvaluationError):
        parse({**GOOD, **change})


def test_missing_field_is_rejected():
    data = dict(GOOD)
    del data["daily"]
    with pytest.raises(EvaluationError, match="daily"):
        parse(data)


def test_scale_is_configurable():
    on_four_levels = {**GOOD, "relevance_score": 3, "importance_score": 2}
    assert parse(on_four_levels, scale_max=3).relevance_score == 3
    with pytest.raises(EvaluationError):
        parse({**on_four_levels, "relevance_score": 4}, scale_max=3)
    with pytest.raises(EvaluationError):
        parse(GOOD, scale_max=3)  # importance_score = 6 : valide sur 0-10, pas sur 0-3


@pytest.mark.parametrize("raw", ["pas du json", "", '{"category": "economy"', "[1, 2]", "null"])
def test_non_object_or_broken_json_is_rejected(raw):
    with pytest.raises(EvaluationError):
        parse_evaluation(raw, CATEGORIES)


def test_json_schema_constrains_generation():
    schema = evaluation_json_schema(["economy", "other"], scale_max=3)
    properties = schema["properties"]
    assert list(properties)[:2] == ["category", "reason"]          # la justification précède les scores
    assert properties["category"]["enum"] == ["economy", "other"]
    assert properties["relevance_score"] == {"type": "integer", "minimum": 0, "maximum": 3}
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(properties)
