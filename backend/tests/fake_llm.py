"""Faux fournisseur de modèle pour les tests : déterministe, avec pannes programmables, sans Ollama ni réseau."""
from __future__ import annotations

import json
import re
from typing import Callable

from app.ai.errors import LLMError
from app.ai.ollama import ChatResult
from app.ai.provider import ProviderStatus


def default_responder(title: str, call_index: int) -> dict:
    """Notes selon des mots du titre : « quantique » = très pertinent ; « majeur » = pertinent ET important."""
    lowered = title.lower()
    if "majeur" in lowered:
        relevance, importance, category = 9, 9, "geopolitics_diplomacy"
    elif "quantique" in lowered:
        relevance, importance, category = 9, 4, "quantum_physics"
    else:
        relevance, importance, category = 2, 1, "other"
    return {"category": category, "reason": "Raison simulée.", "relevance_score": relevance,
            "importance_score": importance, "relevant": relevance >= 6, "daily": importance >= 8}


class FakeProvider:
    model = "fake:model"

    def __init__(self, responder: Callable[[str, int], dict | str | Exception] = default_responder, reachable: bool = True, installed: bool = True):
        self.responder = responder
        self.reachable, self.installed = reachable, installed
        self.titles: list[str] = []          # un élément par appel au modèle (essais compris)
        self.messages: list[list[dict]] = []

    def status(self) -> ProviderStatus:
        if not self.reachable:
            return ProviderStatus(False, self.model, False, "Ollama injoignable sur http://127.0.0.1:11434 (ConnectError)")
        return ProviderStatus(True, self.model, self.installed, None if self.installed else f"modèle absent : ollama pull {self.model}")

    def chat_json(self, messages: list[dict], schema: dict) -> ChatResult:
        match = re.search(r"^Titre : (.*)$", messages[1]["content"], re.M)
        title = match.group(1) if match else "?"
        self.titles.append(title)
        self.messages.append(messages)
        answer = self.responder(title, len(self.titles) - 1)
        if isinstance(answer, Exception):
            raise answer
        return ChatResult(content=answer if isinstance(answer, str) else json.dumps(answer), prompt_tokens=100, output_tokens=20)

    @property
    def distinct_titles(self) -> list[str]:
        return list(dict.fromkeys(self.titles))


def down(_title: str, _index: int) -> Exception:
    return LLMError("Ollama injoignable")
