#!/usr/bin/env python3
"""Vérifie l'environnement de développement de DAILY (phase 1).

Contrôles : Python, Node/npm, git, RAM, espace disque, emplacement du projet
(hors iCloud), serveur Ollama, modèle installé, et un aller-retour réel avec
sortie JSON structurée (la mécanique que DISCOVER utilisera en phase 4).

N'utilise que la bibliothèque standard : peut être lancé avant toute installation.

Usage :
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
    """Exécute une commande et retourne sa sortie, ou None si introuvable/en échec."""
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
        report(FAIL, f"{label} : Python 3.12 ou plus requis (lancez-le via l'environnement virtuel)")


def check_node() -> None:
    node = run(["node", "-v"])
    npm = run(["npm", "-v"])
    if not node:
        report(FAIL, "Node introuvable (brew install node@22)")
        return
    match = re.match(r"v(\d+)\.(\d+)", node)
    major, minor = (int(match.group(1)), int(match.group(2))) if match else (0, 0)
    if (major, minor) >= (20, 19):
        report(OK, f"Node {node}, npm {npm or '?'}")
    else:
        report(FAIL, f"Node {node} : version 20.19 ou plus requise pour Vite")


def check_git() -> None:
    version = run(["git", "--version"])
    report(OK, version) if version else report(FAIL, "git introuvable")


def check_machine() -> None:
    if platform.system() == "Darwin":
        memory = run(["sysctl", "-n", "hw.memsize"])
        if memory:
            report(OK, f"RAM : {int(memory) / 1024**3:.0f} Go ({platform.machine()})")
    free_gb = shutil.disk_usage(PROJECT_ROOT).free / 1024**3
    if free_gb < 15:
        report(WARN, f"Espace disque libre : {free_gb:.0f} Go (chaque modèle Ollama pèse ~5 Go)")
    else:
        report(OK, f"Espace disque libre : {free_gb:.0f} Go")


def check_project_location() -> None:
    path = str(PROJECT_ROOT)
    synced = ("/Documents/", "/Desktop/", "/Mobile Documents/")
    if any(marker in path + "/" for marker in synced):
        report(WARN, f"Projet dans un dossier probablement synchronisé par iCloud : {path}")
        report(WARN, "   Déplacez-le (ex. ~/Developer/daily) pour éviter de corrompre la base SQLite")
    else:
        report(OK, f"Emplacement du projet : {path}")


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
    host, model = config["host"], config["model"]

    try:
        tags = ollama_request(host, "/api/tags", None, timeout=5)
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        report(FAIL, f"Ollama injoignable sur {host} (lancez l'application Ollama)")
        return
    installed = [item["name"] for item in tags.get("models", [])]
    report(OK, f"Ollama joignable ; modèles installés : {', '.join(installed) or 'aucun'}")

    if model not in installed:
        report(FAIL, f"Modèle {model} absent : ollama pull {model}")
        return

    schema = {
        "type": "object",
        "properties": {"status": {"type": "string"}, "number": {"type": "integer"}},
        "required": ["status", "number"],
    }
    payload = {
        "model": model,
        "stream": False,
        "format": schema,
        "keep_alive": config["keep_alive"],
        "options": {"temperature": 0, "num_ctx": config["num_ctx"]},
        "messages": [
            {
                "role": "user",
                "content": 'Réponds en JSON : {"status": "ok", "number": 7}',
            }
        ],
    }
    started = time.monotonic()
    try:
        answer = ollama_request(host, "/api/chat", payload, timeout=config["request_timeout_seconds"])
        content = json.loads(answer["message"]["content"])
        elapsed = time.monotonic() - started
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as error:
        report(FAIL, f"Test JSON structuré avec {model} échoué : {error!r}")
        return
    if isinstance(content.get("status"), str) and isinstance(content.get("number"), int):
        report(OK, f"JSON structuré valide avec {model} en {elapsed:.1f} s (chargement du modèle inclus)")
    else:
        report(FAIL, f"Réponse hors schéma : {content!r}")


def main() -> int:
    settings = load_settings()
    print("Vérification de l'environnement DAILY\n")
    check_python()
    check_node()
    check_git()
    check_machine()
    check_project_location()
    check_ollama(settings)
    print()
    if failures:
        print(f"{failures} problème(s) à corriger.")
        return 1
    print("Environnement prêt.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
