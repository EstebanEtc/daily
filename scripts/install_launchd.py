#!/usr/bin/env python3
"""Génère et installe (sur demande) l'agent launchd macOS pour exécuter DAILY chaque matin.

Usage :
    python scripts/install_launchd.py                          # affiche le plist sans rien modifier
    python scripts/install_launchd.py --install --hour 6 --minute 30
    python scripts/install_launchd.py --uninstall
"""
import argparse
import os
import plistlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABEL = "com.daily.job"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def build_plist(hour: int, minute: int, project_root: Path = ROOT) -> bytes:
    python_bin = project_root / ".venv" / "bin" / "python"
    script_path = project_root / "scripts" / "daily_job.py"
    log_path = project_root / "data" / "logs" / "daily_job.log"
    payload = {
        "Label": LABEL,
        "ProgramArguments": [str(python_bin), str(script_path)],
        "WorkingDirectory": str(project_root),
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        "StandardOutPath": str(log_path),
        "StandardErrorPath": str(log_path),
        "RunAtLoad": False,
    }
    return plistlib.dumps(payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure l'automatisation quotidienne launchd sur macOS.")
    parser.add_argument("--hour", type=int, default=6, help="heure d'exécution (0-23, défaut : 6)")
    parser.add_argument("--minute", type=int, default=30, help="minute d'exécution (0-59, défaut : 30)")
    parser.add_argument("--install", action="store_true", help="écrit le plist et l'active dans launchctl")
    parser.add_argument("--uninstall", action="store_true", help="désactive et supprime le plist")
    arguments = parser.parse_args()

    if not (0 <= arguments.hour <= 23 and 0 <= arguments.minute <= 59):
        print("✗ Heure ou minute invalide.")
        return 1

    domain = f"gui/{os.getuid()}"
    if arguments.uninstall:
        subprocess.run(["launchctl", "bootout", domain, str(PLIST_PATH)], check=False)
        if PLIST_PATH.exists():
            PLIST_PATH.unlink()
            print(f"✓ Agent supprimé : {PLIST_PATH}")
        else:
            print("Aucun agent installé.")
        return 0

    plist_bytes = build_plist(arguments.hour, arguments.minute)
    if not arguments.install:
        print(plist_bytes.decode("utf-8"))
        print(f"Pour installer : python scripts/install_launchd.py --install --hour {arguments.hour} --minute {arguments.minute}")
        return 0

    (ROOT / "data" / "logs").mkdir(parents=True, exist_ok=True)
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    PLIST_PATH.write_bytes(plist_bytes)
    subprocess.run(["launchctl", "bootout", domain, str(PLIST_PATH)], check=False)
    subprocess.run(["launchctl", "bootstrap", domain, str(PLIST_PATH)], check=True)
    print(f"✓ Agent launchd installé ({arguments.hour:02d}:{arguments.minute:02d}) : {PLIST_PATH}")
    print(f"  Journaux : {ROOT / 'data' / 'logs' / 'daily_job.log'}")
    wake_min = (arguments.minute - 2) % 60
    wake_hour = arguments.hour if arguments.minute >= 2 else (arguments.hour - 1) % 24
    print(f"  Optionnel (réveil Mac sur secteur avant le job) : sudo pmset repeat wakeorpoweron MTWRFSU {wake_hour:02d}:{wake_min:02d}:00")
    return 0


if __name__ == "__main__":
    sys.exit(main())
