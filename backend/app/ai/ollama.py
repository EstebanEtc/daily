"""Client Ollama bas niveau (HTTP), avec sortie JSON structurée.

Phase 4 le placera derrière l'interface ``LLMProvider`` ; aucun autre module ne doit parler à Ollama.
Toute erreur (réseau, modèle absent, délai dépassé) est convertie en ``OllamaError``.
"""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.ai.errors import LLMError


class OllamaError(LLMError):
    """Ollama est injoignable, le modèle est absent ou la requête a échoué."""


@dataclass(frozen=True)
class ChatResult:
    content: str
    prompt_tokens: int = 0
    output_tokens: int = 0
    load_ms: int = 0       # chargement du modèle en mémoire (non nul au premier appel)
    total_ms: int = 0      # durée totale mesurée par Ollama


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
            raise OllamaError("délai dépassé (le modèle est peut-être trop lent ou trop gros)") from error
        except httpx.HTTPError as error:
            raise OllamaError(f"Ollama injoignable sur {self._host} ({type(error).__name__})") from error

    def list_models(self) -> list[str]:
        response = self._request("GET", "/api/tags")
        if response.status_code != 200:
            raise OllamaError(f"Ollama a répondu HTTP {response.status_code}")
        return [item["name"] for item in response.json().get("models", [])]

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
        """Un appel de chat avec sortie contrainte par ``schema``.

        ``think=False`` désactive le mode « raisonnement » des modèles qui en ont un (Qwen3...) : plus
        rapide et JSON plus propre. Si le modèle ne gère pas ce paramètre, la requête est refaite sans lui.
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
            self._models_without_think.add(model)  # ce modèle n'accepte pas le paramètre : on ne le renvoie plus
            payload.pop("think")
            response = self._request("POST", "/api/chat", payload)

        if response.status_code == 404:
            raise OllamaError(f"modèle introuvable : ollama pull {model}")
        if response.status_code != 200:
            raise OllamaError(f"Ollama a répondu HTTP {response.status_code} : {response.text[:200]}")
        try:
            body = response.json()
            content = body["message"]["content"]
        except (ValueError, KeyError, TypeError) as error:
            raise OllamaError("réponse d'Ollama illisible") from error
        return ChatResult(
            content=content,
            prompt_tokens=int(body.get("prompt_eval_count") or 0),
            output_tokens=int(body.get("eval_count") or 0),
            load_ms=_ns_to_ms(body.get("load_duration")),
            total_ms=_ns_to_ms(body.get("total_duration")),
        )
