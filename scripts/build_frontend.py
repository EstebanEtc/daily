#!/usr/bin/env python3
"""Build the frontend (React + Vite + TypeScript) into frontend/dist, then served by python scripts/run.py.

Prerequisites: Node.js and npm (brew install node@22). Only needed after editing frontend/;
the shipped interface is already built.

Usage:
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
        print("npm not found. Install Node.js: brew install node@22")
        return 1
    try:
        if not (FRONTEND / "node_modules").exists():
            run(["npm", "ci"])  # install exact versions from package-lock.json
        run(["npm", "run", "build"])
    except subprocess.CalledProcessError as error:
        print(f"Command failed (exit code {error.returncode}).")
        return 1
    print("Frontend built into frontend/dist.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
