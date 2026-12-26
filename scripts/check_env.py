#!/usr/bin/env python3
"""Check the DAILY development environment.

Checks: Python, Node/npm, git, RAM, disk space, project location
(outside iCloud), Ollama server, installed model, and a real round trip with
structured JSON output (the mechanism DISCOVER uses).

Uses only the standard library (plus app.core.config): can be run before setup.

Usage:
    python scripts/check_env.py
"""
from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.core.config import load_settings  # noqa: E402

OK, WARN, FAIL = "✓", "!", "✗"
failures = 0


def report(symbol: str, message: str) -> None:
    global failures
    if symbol == FAIL:
        failures += 1
    print(f" {symbol} {message}")


def run(command: list[str]) -> str | None:
    """Run a command and return its stdout, or None if missing/failed."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def check_python() -> None:
    version = sys.version_info
    label = f"Python {version.major}.{version.minor}.{version.micro}"
    if (version.major, version.minor) >= (3, 12):
        report(OK, label)
    else:
        report(FAIL, f"{label}: Python 3.12 or higher required (run via the virtual environment)")


def _node_install_hint() -> str:
    system = platform.system()
    if system == "Darwin":
        return "brew install node@22"
    if system == "Linux":
        return "install Node 22 via your package manager or nvm"
    return "install Node 22 from https://nodejs.org/"


def _ollama_start_hint() -> str:
    if platform.system() == "Darwin":
        return "start the Ollama app"
    return "start the Ollama service (e.g. ollama serve)"


def check_node() -> None:
    node = run(["node", "-v"])
    npm = run(["npm", "-v"])
    if not node:
        report(FAIL, f"Node not found ({_node_install_hint()})")
        return
    match = re.match(r"v(\d+)\.(\d+)", node)
    major, minor = (int(match.group(1)), int(match.group(2))) if match else (0, 0)
    if (major, minor) >= (22, 12):
        report(OK, f"Node {node}, npm {npm or '?'}")
    else:
        report(FAIL, f"Node {node}: version 22.12 or higher required for Vitest/Vite")


def check_git() -> None:
    version = run(["git", "--version"])
    report(OK, version) if version else report(FAIL, "git not found")


def check_machine() -> None:
    if platform.system() == "Darwin":
        memory = run(["sysctl", "-n", "hw.memsize"])
        if memory:
            report(OK, f"RAM: {int(memory) / 1024**3:.0f} GB ({platform.machine()})")
    free_gb = shutil.disk_usage(PROJECT_ROOT).free / 1024**3
    if free_gb < 15:
        report(WARN, f"Free disk space: {free_gb:.0f} GB (each Ollama model is ~5 GB)")
    else:
        report(OK, f"Free disk space: {free_gb:.0f} GB")


def check_project_location() -> None:
    path = str(PROJECT_ROOT)
    synced = ("/Documents/", "/Desktop/", "/Mobile Documents/")
    if any(marker in path + "/" for marker in synced):
        report(WARN, f"Project is inside a folder likely synced by iCloud: {path}")
        report(WARN, "   Move it (e.g. ~/Developer/daily) to avoid corrupting the SQLite database")
    else:
        report(OK, f"Project location: {path}")


def ollama_request(host: str, endpoint: str, payload: dict | None, timeout: int) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        f"{host}{endpoint}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if payload is not None else "GET",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def check_ollama(settings: dict) -> None:
    config = settings["ollama"]
    host, model = config["host"].rstrip("/"), config["model"]

    try:
        tags = ollama_request(host, "/api/tags", None, timeout=5)
    except (urllib.error.URLError, OSError, TypeError, AttributeError, json.JSONDecodeError):
        report(FAIL, f"Ollama unreachable at {host} ({_ollama_start_hint()})")
        return
    installed = [item["name"] for item in tags.get("models", []) if isinstance(item, dict) and isinstance(item.get("name"), str)]
    report(OK, f"Ollama reachable; installed models: {', '.join(installed) or 'none'}")

    if model not in installed and f"{model}:latest" not in installed:
        report(FAIL, f"Model {model} not found: ollama pull {model}")
        return

    schema = {
        "type": "object",
        "properties": {"status": {"type": "string"}, "number": {"type": "integer"}},
        "required": ["status", "number"],
    }
    payload = {
        "model": model,
        "stream": False,
        "think": False,
        "format": schema,
        "keep_alive": config["keep_alive"],
        "options": {"temperature": 0, "num_ctx": config["num_ctx"], "num_predict": 200},
        "messages": [
            {
                "role": "user",
                "content": 'Respond in JSON: {"status": "ok", "number": 7}',
            }
        ],
    }
    started = time.monotonic()
    try:
        try:
            answer = ollama_request(host, "/api/chat", payload, timeout=config["request_timeout_seconds"])
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace").lower()
            if error.code == 400 and "think" in body:
                payload.pop("think", None)
                answer = ollama_request(host, "/api/chat", payload, timeout=config["request_timeout_seconds"])
            else:
                raise
        content = json.loads(answer["message"]["content"])
        elapsed = time.monotonic() - started
    except (urllib.error.URLError, OSError, TypeError, AttributeError, KeyError, json.JSONDecodeError) as error:
        report(FAIL, f"Structured JSON test with {model} failed: {error!r}")
        return
    if isinstance(content.get("status"), str) and isinstance(content.get("number"), int):
        report(OK, f"Valid structured JSON with {model} in {elapsed:.1f} s (including model load)")
    else:
        report(FAIL, f"Response outside schema: {content!r}")


def main() -> int:
    settings = load_settings()
    print("Checking DAILY environment\n")
    check_python()
    check_node()
    check_git()
    check_machine()
    check_project_location()
    check_ollama(settings)
    print()
    if failures:
        print(f"{failures} issue(s) to fix.")
        return 1
    print("Environment ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
