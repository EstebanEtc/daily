"""Évaluation d'un article par le modèle, avec validation stricte et correction automatique des réponses invalides."""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Callable

from app.ai.errors import LLMError
from app.ai.ollama import ChatResult
from app.ai.schemas import Evaluation, EvaluationError, parse_evaluation


@dataclass
class EvalRecord:
    article_id: int
    ok: bool
    first_try_ok: bool
    attempts: int
    latency_ms: int                    # durée totale (tous les essais)
    prompt_tokens: int = 0
    output_tokens: int = 0
    evaluation: Evaluation | None = None
    error: str | None = None
    raw: str | None = None             # dernière réponse brute, pour comprendre un échec

    @property
    def technical_failure(self) -> bool:
        """Échec sans la moindre réponse du modèle (injoignable, délai dépassé) : distinct d'une réponse invalide."""
        return not self.ok and self.raw is None

    def to_dict(self) -> dict:
        """Forme JSON, pour recalculer les résultats plus tard sans réinterroger le modèle."""
        data = asdict(self)
        data["evaluation"] = self.evaluation.model_dump() if self.evaluation else None
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "EvalRecord":
        evaluation = data.get("evaluation")
        return cls(**{**data, "evaluation": Evaluation.model_validate(evaluation) if evaluation else None})


def evaluate_article(
    chat: Callable[[list[dict]], ChatResult],
    messages: list[dict],
    categories: set[str],
    scale_max: int,
    max_attempts: int,
    article_id: int = 0,
) -> EvalRecord:
    """Appelle le modèle et valide la réponse.

    Avec ``temperature`` à 0, renvoyer la même requête redonnerait la même réponse invalide. À chaque
    nouvel essai, on ajoute donc la réponse fautive et l'erreur constatée pour demander une correction.
    Un échec technique (``LLMError``) est réessayé à l'identique.
    """
    started = time.monotonic()
    conversation = list(messages)
    prompt_tokens = output_tokens = 0
    error: str | None = None
    raw: str | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            result = chat(conversation)
        except LLMError as exc:
            error = str(exc)
            continue
        prompt_tokens += result.prompt_tokens
        output_tokens += result.output_tokens
        raw = result.content
        try:
            evaluation = parse_evaluation(raw, categories, scale_max)
        except EvaluationError as exc:
            error = str(exc)
            conversation = list(messages) + [
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": f"Ta réponse n'est pas valide : {error}. Réponds à nouveau, uniquement par "
                    "l'objet JSON conforme au format demandé.",
                },
            ]
            continue
        return EvalRecord(
            article_id=article_id, ok=True, first_try_ok=attempt == 1, attempts=attempt,
            latency_ms=int((time.monotonic() - started) * 1000), prompt_tokens=prompt_tokens,
            output_tokens=output_tokens, evaluation=evaluation, raw=raw,
        )
    return EvalRecord(
        article_id=article_id, ok=False, first_try_ok=False, attempts=max_attempts,
        latency_ms=int((time.monotonic() - started) * 1000), prompt_tokens=prompt_tokens,
        output_tokens=output_tokens, error=error, raw=raw,
    )
