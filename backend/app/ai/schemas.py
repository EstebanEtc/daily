"""Format de la réponse du modèle : schéma JSON transmis à Ollama et validation stricte."""
from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator


class EvaluationError(ValueError):
    """La réponse du modèle n'est pas une évaluation valide (JSON invalide ou hors schéma)."""


class Evaluation(BaseModel):
    """Évaluation éditoriale d'un article. Aucun résumé : ``reason`` est une justification courte.

    Validation stricte : pas de champ en trop, pas de conversion de types ("8" est refusé),
    catégorie et échelle des scores vérifiées grâce au contexte de validation.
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
            raise ValueError(f"catégorie inconnue : {value!r}")
        return value

    @field_validator("relevance_score", "importance_score")
    @classmethod
    def _score_is_in_scale(cls, value: int, info: ValidationInfo) -> int:
        maximum = (info.context or {}).get("scale_max", 10)
        if not 0 <= value <= maximum:
            raise ValueError(f"score hors échelle (0-{maximum}) : {value}")
        return value


def parse_evaluation(raw: str, categories: set[str] | list[str], scale_max: int = 10) -> Evaluation:
    """Valide la réponse brute du modèle. Lève ``EvaluationError`` avec un message exploitable."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise EvaluationError(f"JSON invalide : {error.msg}") from error
    if not isinstance(data, dict):
        raise EvaluationError("la réponse doit être un objet JSON")
    try:
        return Evaluation.model_validate(
            data, context={"categories": set(categories), "scale_max": scale_max}
        )
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])} : {item['msg']}" for item in error.errors()
        )
        raise EvaluationError(f"évaluation invalide ({problems})") from error


def evaluation_json_schema(category_keys: list[str], scale_max: int = 10) -> dict[str, Any]:
    """Schéma JSON transmis à Ollama (paramètre ``format``) pour contraindre la génération.

    L'ordre des propriétés est celui de la génération : la justification précède les scores,
    ce qui aide le modèle à décider de façon cohérente. La validation Pydantic reste la référence :
    le schéma contraint, mais on ne lui fait jamais confiance seul.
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
