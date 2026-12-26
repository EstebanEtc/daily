"""Article evaluation by the model, with strict validation and automatic retry on invalid responses."""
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
    latency_ms: int                    # total duration (all attempts)
    prompt_tokens: int = 0
    output_tokens: int = 0
    evaluation: Evaluation | None = None
    error: str | None = None
    raw: str | None = None             # last raw response, for diagnosing failures
    last_was_technical: bool | None = None

    @property
    def technical_failure(self) -> bool:
        """Failure without any model response (unreachable, timeout): distinct from an invalid response."""
        return not self.ok and (self.last_was_technical if self.last_was_technical is not None else self.raw is None)

    def to_dict(self) -> dict:
        """JSON form, to rescore results later without calling the model again."""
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
    """Call the model and validate the response.

    With ``temperature`` set to 0, resending the exact same request would produce the same invalid
    response. On each retry, we therefore append the faulty response and the error message to ask
    for a correction. A technical failure (``LLMError``) is retried unchanged.
    """
    started = time.monotonic()
    conversation = list(messages)
    prompt_tokens = output_tokens = 0
    error: str | None = None
    raw: str | None = None
    last_was_technical: bool | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            result = chat(conversation)
        except LLMError as exc:
            error = str(exc)
            last_was_technical = True
            continue
        prompt_tokens += result.prompt_tokens
        output_tokens += result.output_tokens
        raw = result.content
        last_was_technical = False
        try:
            evaluation = parse_evaluation(raw, categories, scale_max)
        except EvaluationError as exc:
            error = str(exc)
            conversation = list(messages) + [
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": f"Your response is invalid: {error}. Respond again using only "
                    "the JSON object matching the requested format.",
                },
            ]
            continue
        return EvalRecord(
            article_id=article_id, ok=True, first_try_ok=attempt == 1, attempts=attempt,
            latency_ms=int((time.monotonic() - started) * 1000), prompt_tokens=prompt_tokens,
            output_tokens=output_tokens, evaluation=evaluation, raw=raw, last_was_technical=False,
        )
    return EvalRecord(
        article_id=article_id, ok=False, first_try_ok=False, attempts=max_attempts,
        latency_ms=int((time.monotonic() - started) * 1000), prompt_tokens=prompt_tokens,
        output_tokens=output_tokens, error=error, raw=raw, last_was_technical=last_was_technical,
    )
