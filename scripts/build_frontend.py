#!/usr/bin/env python3
"""Compile l'interface (React + Vite + TypeScript) dans frontend/dist, servie ensuite par python scripts/run.py.

Prérequis : Node.js et npm (brew install node@22). Nécessaire seulement après une modification du dossier frontend/ ;
l'interface livrée est déjà compilée.

Usage :
    python scripts/build_frontend.py
"""
import shutil
import subprocess
import sys
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def run(command: list[str]) -> None:
    print("$", " ".join(command), flush=True)
    subprocess.run(command, cwd=FRONTEND, check=True)


def main() -> int:
    if shutil.which("npm") is None:
        print("npm est introuvable. Installez Node.js : brew install node@22")
        return 1
    try:
        if not (FRONTEND / "node_modules").exists():
            run(["npm", "ci"])  # installe exactement les versions de package-lock.json
        run(["npm", "run", "build"])
    except subprocess.CalledProcessError as error:
        print(f"Échec de la commande (code {error.returncode}).")
        return 1
    print("Interface compilée dans frontend/dist.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
