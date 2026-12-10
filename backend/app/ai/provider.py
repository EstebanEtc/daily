"""Interface ``LLMProvider`` : le reste de l'application ne connaît JAMAIS Ollama directement.

Remplacer Ollama par un autre moteur revient à écrire une autre classe qui respecte ce protocole.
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
        """État du fournisseur (joignable, modèle installé). Ne lève jamais d'exception."""
        ...

    def chat_json(self, messages: list[dict], schema: dict) -> ChatResult:
        """Un appel avec sortie JSON contrainte par ``schema``. Lève ``LLMError`` en cas d'échec technique."""
        ...


class OllamaProvider:
    """Fournisseur basé sur l'application Ollama locale, configuré par la section [ollama] de settings.toml."""

    def __init__(self, settings: dict, client: OllamaClient | None = None, status_client: OllamaClient | None = None) -> None:
        self.model: str = settings["model"]
        self._temperature = settings["temperature"]
        self._num_predict = settings["num_predict"]
        self._client = client or OllamaClient(
            settings["host"], settings["request_timeout_seconds"], settings["num_ctx"], settings["keep_alive"]
        )
        # État : réponse rapide attendue (Ollama arrêté = « connexion refusée » immédiate, pas 2 minutes d'attente).
        self._status_client = status_client or OllamaClient(settings["host"], 3, settings["num_ctx"], settings["keep_alive"])

    def close(self) -> None:
        self._client.close()
        self._status_client.close()

    def status(self) -> ProviderStatus:
        try:
            installed = self._status_client.has_model(self.model)
        except OllamaError as error:
            return ProviderStatus(False, self.model, False, str(error))
        return ProviderStatus(True, self.model, installed, None if installed else f"modèle absent : ollama pull {self.model}")

    def chat_json(self, messages: list[dict], schema: dict) -> ChatResult:
        return self._client.chat_json(
            self.model, messages, schema, temperature=self._temperature, num_predict=self._num_predict
        )
