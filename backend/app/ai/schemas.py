"""Model response format: JSON schema sent to Ollama and strict validation."""
from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator


class EvaluationError(ValueError):
    """The model response is not a valid evaluation (invalid JSON or schema mismatch)."""


class Evaluation(BaseModel):
    """Editorial evaluation of an article. No summary: ``reason`` is a brief justification.

    Strict validation: no extra fields, no type coercion ("8" is rejected),
    category and score range checked via validation context.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    category: str
    reason: str = Field(min_length=1, max_length=400)
    relevance_score: int
    importance_score: int
    relevant: bool
    daily: bool

    @field_validator("category")
    @classmethod
    def _category_is_allowed(cls, value: str, info: ValidationInfo) -> str:
        allowed = (info.context or {}).get("categories")
        if allowed is not None and value not in allowed:
            raise ValueError(f"unknown category: {value!r}")
        return value

    @field_validator("relevance_score", "importance_score")
    @classmethod
    def _score_is_in_scale(cls, value: int, info: ValidationInfo) -> int:
        maximum = (info.context or {}).get("scale_max", 10)
        if not 0 <= value <= maximum:
            raise ValueError(f"score out of range (0-{maximum}): {value}")
        return value


def parse_evaluation(raw: str, categories: set[str] | list[str], scale_max: int = 10) -> Evaluation:
    """Validate the raw model response. Raises ``EvaluationError`` with an actionable message."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise EvaluationError(f"invalid JSON: {error.msg}") from error
    if not isinstance(data, dict):
        raise EvaluationError("response must be a JSON object")
    try:
        return Evaluation.model_validate(
            data, context={"categories": set(categories), "scale_max": scale_max}
        )
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in error.errors()
        )
        raise EvaluationError(f"invalid evaluation ({problems})") from error


def evaluation_json_schema(category_keys: list[str], scale_max: int = 10) -> dict[str, Any]:
    """JSON schema sent to Ollama (``format`` parameter) to constrain generation.

    Property order matches generation order: the justification precedes the scores,
    which helps the model decide consistently. Pydantic validation remains the source of truth:
    the schema constrains output, but we never rely on it alone.
    """
    score = {"type": "integer", "minimum": 0, "maximum": scale_max}
    properties = {
        "category": {"type": "string", "enum": list(category_keys)},
        "reason": {"type": "string"},
        "relevance_score": score,
        "importance_score": score,
        "relevant": {"type": "boolean"},
        "daily": {"type": "boolean"},
    }
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
