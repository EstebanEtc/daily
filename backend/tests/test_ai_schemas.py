import json

import pytest

from app.ai.schemas import EvaluationError, evaluation_json_schema, parse_evaluation

CATEGORIES = {"quantum_physics", "economy", "other"}
GOOD = {
    "category": "economy", "reason": "Major trade agreement between two blocs.",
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
        {"relevance_score": "8"},          # no type coercion
        {"relevance_score": True},         # booleans are not integers
        {"relevance_score": 11},           # out of range
        {"importance_score": -1},
        {"category": "sport"},             # unknown category
        {"relevant": 1},                   # integers are not booleans
        {"reason": ""},
        {"reason": "x" * 401},
        {"unexpected": "extra field"},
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
        parse(GOOD, scale_max=3)  # importance_score = 6: valid on 0-10, not on 0-3


@pytest.mark.parametrize("raw", ["not json", "", '{"category": "economy"', "[1, 2]", "null"])
def test_non_object_or_broken_json_is_rejected(raw):
    with pytest.raises(EvaluationError):
        parse_evaluation(raw, CATEGORIES)


def test_json_schema_constrains_generation():
    schema = evaluation_json_schema(["economy", "other"], scale_max=3)
    properties = schema["properties"]
    assert list(properties)[:2] == ["category", "reason"]          # reason precedes scores
    assert properties["category"]["enum"] == ["economy", "other"]
    assert properties["relevance_score"] == {"type": "integer", "minimum": 0, "maximum": 3}
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(properties)
