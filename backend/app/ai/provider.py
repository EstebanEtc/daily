"""``LLMProvider`` interface: the rest of the application NEVER knows about Ollama directly.

Replacing Ollama with another backend means writing another class matching this protocol.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.ai.ollama import ChatResult, OllamaClient, OllamaError


@dataclass(frozen=True)
class ProviderStatus:
    reachable: bool
    model: str
    model_installed: bool
    error: str | None = None

    @property
    def ready(self) -> bool:
        return self.reachable and self.model_installed


class LLMProvider(Protocol):
    model: str

    def status(self) -> ProviderStatus:
        """Provider status (reachable, model installed). Never raises."""
        ...

    def chat_json(self, messages: list[dict], schema: dict) -> ChatResult:
        """A single call with JSON output constrained by ``schema``. Raises ``LLMError`` on technical failure."""
        ...


class OllamaProvider:
    """Provider backed by the local Ollama app, configured via [ollama] in settings.toml."""

    def __init__(self, settings: dict, client: OllamaClient | None = None, status_client: OllamaClient | None = None) -> None:
        self.model: str = settings["model"]
        self._temperature = settings["temperature"]
        self._num_predict = settings["num_predict"]
        self._client = client or OllamaClient(
            settings["host"], settings["request_timeout_seconds"], settings["num_ctx"], settings["keep_alive"]
        )
        # Status check: expect a fast reply (Ollama stopped = immediate connection refused, not a 2-minute wait).
        self._status_client = status_client or OllamaClient(settings["host"], 3, settings["num_ctx"], settings["keep_alive"])

    def close(self) -> None:
        self._client.close()
        self._status_client.close()

    def list_models(self) -> list[str]:
        try:
            return sorted(self._status_client.list_models())
        except OllamaError:
            return []

    def status(self) -> ProviderStatus:
        try:
            installed = self._status_client.has_model(self.model)
        except OllamaError as error:
            return ProviderStatus(False, self.model, False, str(error))
        return ProviderStatus(True, self.model, installed, None if installed else f"missing model: ollama pull {self.model}")

    def chat_json(self, messages: list[dict], schema: dict) -> ChatResult:
        return self._client.chat_json(
            self.model, messages, schema, temperature=self._temperature, num_predict=self._num_predict
        )
