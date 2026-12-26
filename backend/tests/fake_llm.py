"""Fake model provider for tests: deterministic, with programmable failures, no Ollama or network."""
from __future__ import annotations

import json
import re
from typing import Callable

from app.ai.errors import LLMError
from app.ai.ollama import ChatResult
from app.ai.provider import ProviderStatus


def default_responder(title: str, call_index: int) -> dict:
    """Scores based on title keywords: "quantum" = very relevant; "major" = relevant AND important."""
    lowered = title.lower()
    if "major" in lowered:
        relevance, importance, category = 9, 9, "geopolitics_diplomacy"
    elif "quantum" in lowered:
        relevance, importance, category = 9, 4, "quantum_physics"
    else:
        relevance, importance, category = 2, 1, "other"
    return {"category": category, "reason": "Simulated reason.", "relevance_score": relevance,
            "importance_score": importance, "relevant": relevance >= 6, "daily": importance >= 8}


class FakeProvider:
    model = "fake:model"

    def __init__(
        self,
        responder: Callable[[str, int], dict | str | Exception] = default_responder,
        reachable: bool = True,
        installed: bool = True,
        models: list[str] | None = None,
    ):
        self.responder = responder
        self.reachable, self.installed = reachable, installed
        self.models = models
        self.titles: list[str] = []          # one entry per model call (including retries)
        self.messages: list[list[dict]] = []

    def list_models(self) -> list[str]:
        if not self.reachable:
            return []
        if self.models is not None:
            return list(self.models)
        return [self.model] if self.installed else []

    def status(self) -> ProviderStatus:
        if not self.reachable:
            return ProviderStatus(False, self.model, False, "Ollama unreachable at http://127.0.0.1:11434 (ConnectError)")
        return ProviderStatus(True, self.model, self.installed, None if self.installed else f"missing model: ollama pull {self.model}")

    def chat_json(self, messages: list[dict], schema: dict) -> ChatResult:
        match = re.search(r"^Title: (.*)$", messages[1]["content"], re.M)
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
    return LLMError("Ollama unreachable")
