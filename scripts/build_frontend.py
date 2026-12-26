#!/usr/bin/env python3
"""Build the frontend (React + Vite + TypeScript) into frontend/dist, then served by python scripts/run.py.

Prerequisites: Node.js 22.12+ and npm. Run this after cloning (frontend/dist is not committed)
and whenever you edit frontend/.

Usage:
    python scripts/build_frontend.py
"""
import platform
import shutil
import subprocess
import sys
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def _node_install_hint() -> str:
    system = platform.system()
    if system == "Darwin":
        return "brew install node@22"
    if system == "Linux":
        return "install Node 22 via your package manager or nvm"
    return "install Node 22 from https://nodejs.org/"


def _needs_install(frontend_dir: Path) -> bool:
    node_modules = frontend_dir / "node_modules"
    if not node_modules.exists():
        return True
    lockfile = frontend_dir / "package-lock.json"
    installed_lock = node_modules / ".package-lock.json"
    if not lockfile.is_file() or not installed_lock.is_file():
        return True
    return lockfile.stat().st_mtime > installed_lock.stat().st_mtime


def run(command: list[str]) -> None:
    print("$", " ".join(command), flush=True)
    subprocess.run(command, cwd=FRONTEND, check=True)


def main() -> int:
    if shutil.which("npm") is None:
        print(f"npm not found. Install Node.js: {_node_install_hint()}")
        return 1
    try:
        if _needs_install(FRONTEND):
            run(["npm", "ci"])  # install exact versions from package-lock.json
        run(["npm", "run", "build"])
    except subprocess.CalledProcessError as error:
        print(f"Command failed (exit code {error.returncode}).")
        return 1
    print("Frontend built into frontend/dist.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
