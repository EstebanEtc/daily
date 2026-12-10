import json

import httpx
import pytest

from app.ai.ollama import OllamaClient, OllamaError

SCHEMA = {"type": "object"}
MESSAGES = [{"role": "user", "content": "Bonjour"}]
SUCCESS = {
    "message": {"content": '{"ok": true}'}, "prompt_eval_count": 120, "eval_count": 40,
    "load_duration": 2_000_000_000, "total_duration": 3_500_000_000,
}


def client_with(handler) -> tuple[OllamaClient, list[dict]]:
    bodies: list[dict] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content) if request.content else {})
        return handler(request)

    http = httpx.Client(transport=httpx.MockTransport(wrapped))
    return OllamaClient("http://ollama.test", num_ctx=2048, client=http), bodies


def test_chat_json_sends_constrained_request_and_parses_stats():
    client, bodies = client_with(lambda r: httpx.Response(200, json=SUCCESS))
    result = client.chat_json("m", MESSAGES, SCHEMA, temperature=0, num_predict=300)
    assert (result.content, result.prompt_tokens, result.output_tokens) == ('{"ok": true}', 120, 40)
    assert (result.load_ms, result.total_ms) == (2000, 3500)
    sent = bodies[0]
    assert sent["stream"] is False and sent["format"] == SCHEMA and sent["think"] is False
    assert sent["options"] == {"temperature": 0, "num_ctx": 2048, "num_predict": 300}


def test_models_without_thinking_support_are_retried_without_the_parameter_and_remembered():
    def handler(request):
        if json.loads(request.content).get("think") is False:
            return httpx.Response(400, json={"error": '"m" does not support thinking'})
        return httpx.Response(200, json=SUCCESS)

    client, bodies = client_with(handler)
    assert client.chat_json("m", MESSAGES, SCHEMA).content == '{"ok": true}'
    assert len(bodies) == 2 and "think" not in bodies[1]
    client.chat_json("m", MESSAGES, SCHEMA)
    assert len(bodies) == 3 and "think" not in bodies[2]       # plus de tentative inutile


def test_other_400_errors_are_not_mistaken_for_thinking_support():
    client, _ = client_with(lambda r: httpx.Response(400, json={"error": "invalid format"}))
    with pytest.raises(OllamaError, match="400"):
        client.chat_json("m", MESSAGES, SCHEMA)


def test_missing_model_gives_the_pull_command():
    client, _ = client_with(lambda r: httpx.Response(404, json={"error": "model not found"}))
    with pytest.raises(OllamaError, match="ollama pull qwen3:8b"):
        client.chat_json("qwen3:8b", MESSAGES, SCHEMA)


def test_server_error_unreadable_body_and_network_failures_become_ollama_errors():
    client, _ = client_with(lambda r: httpx.Response(500, text="boom"))
    with pytest.raises(OllamaError, match="500"):
        client.chat_json("m", MESSAGES, SCHEMA)
    client, _ = client_with(lambda r: httpx.Response(200, text="pas du json"))
    with pytest.raises(OllamaError, match="illisible"):
        client.chat_json("m", MESSAGES, SCHEMA)

    def refuse(request):
        raise httpx.ConnectError("refusé")

    client, _ = client_with(refuse)
    with pytest.raises(OllamaError, match="injoignable"):
        client.chat_json("m", MESSAGES, SCHEMA)

    def too_slow(request):
        raise httpx.ReadTimeout("lent")

    client, _ = client_with(too_slow)
    with pytest.raises(OllamaError, match="délai"):
        client.chat_json("m", MESSAGES, SCHEMA)


def test_list_and_has_model_handle_latest_suffix():
    client, _ = client_with(lambda r: httpx.Response(200, json={"models": [{"name": "qwen2.5:7b"}, {"name": "gemma4:latest"}]}))
    assert client.list_models() == ["qwen2.5:7b", "gemma4:latest"]
    assert client.has_model("qwen2.5:7b") and client.has_model("gemma4") and not client.has_model("qwen3:8b")
