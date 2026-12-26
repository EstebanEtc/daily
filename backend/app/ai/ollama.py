"""Low-level Ollama client (HTTP) with structured JSON output.

Phase 4 wraps it behind the ``LLMProvider`` interface; no other module should talk to Ollama.
Any error (network, missing model, timeout) is converted into ``OllamaError``.
"""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.ai.errors import LLMError


class OllamaError(LLMError):
    """Ollama is unreachable, the model is missing, or the request failed."""


@dataclass(frozen=True)
class ChatResult:
    content: str
    prompt_tokens: int = 0
    output_tokens: int = 0
    load_ms: int = 0       # model loading time in memory (non-zero on first call)
    total_ms: int = 0      # total duration reported by Ollama


def _ns_to_ms(value: object) -> int:
    return int(value / 1_000_000) if isinstance(value, (int, float)) else 0


class OllamaClient:
    def __init__(
        self,
        host: str,
        timeout_seconds: float = 120,
        num_ctx: int = 4096,
        keep_alive: str = "10m",
        client: httpx.Client | None = None,
    ) -> None:
        self._host = host.rstrip("/")
        self._num_ctx = num_ctx
        self._keep_alive = keep_alive
        self._client = client or httpx.Client(timeout=httpx.Timeout(timeout_seconds))
        self._models_without_think: set[str] = set()

    def close(self) -> None:
        self._client.close()

    def _request(self, method: str, path: str, payload: dict | None = None) -> httpx.Response:
        try:
            return self._client.request(method, f"{self._host}{path}", json=payload)
        except httpx.TimeoutException as error:
            raise OllamaError("timeout exceeded (the model may be too slow or too large)") from error
        except httpx.HTTPError as error:
            raise OllamaError(f"Ollama unreachable at {self._host} ({type(error).__name__})") from error

    def list_models(self) -> list[str]:
        response = self._request("GET", "/api/tags")
        if response.status_code != 200:
            raise OllamaError(f"Ollama returned HTTP {response.status_code}")
        try:
            body = response.json()
            models = body.get("models", [])
            if not isinstance(models, list):
                raise TypeError("models must be a list")
            names: list[str] = []
            for item in models:
                if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                    raise TypeError("invalid model entry")
                names.append(item["name"])
            return names
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise OllamaError("unreadable response from Ollama") from error

    def has_model(self, model: str) -> bool:
        installed = self.list_models()
        return model in installed or f"{model}:latest" in installed

    def chat_json(
        self,
        model: str,
        messages: list[dict],
        schema: dict,
        temperature: float = 0,
        num_predict: int = 400,
        think: bool | None = False,
    ) -> ChatResult:
        """A chat call with output constrained by ``schema``.

        ``think=False`` disables the "reasoning" mode of models that support it (Qwen3...): faster
        and cleaner JSON. If the model does not support this parameter, the request is retried without it.
        """
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "format": schema,
            "keep_alive": self._keep_alive,
            "options": {"temperature": temperature, "num_ctx": self._num_ctx, "num_predict": num_predict},
        }
        if think is not None and model not in self._models_without_think:
            payload["think"] = think

        response = self._request("POST", "/api/chat", payload)
        if response.status_code == 400 and "think" in payload and "think" in response.text.lower():
            self._models_without_think.add(model)  # this model does not accept the parameter: stop sending it
            payload.pop("think")
            response = self._request("POST", "/api/chat", payload)

        if response.status_code == 404:
            raise OllamaError(f"model not found: ollama pull {model}")
        if response.status_code != 200:
            raise OllamaError(f"Ollama returned HTTP {response.status_code}: {response.text[:200]}")
        try:
            body = response.json()
            content = body["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("content must be a string")
            prompt_tokens = int(body.get("prompt_eval_count") or 0)
            output_tokens = int(body.get("eval_count") or 0)
            load_ms = _ns_to_ms(body.get("load_duration"))
            total_ms = _ns_to_ms(body.get("total_duration"))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise OllamaError("unreadable response from Ollama") from error
        return ChatResult(
            content=content,
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            load_ms=load_ms,
            total_ms=total_ms,
        )
