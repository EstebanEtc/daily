#!/usr/bin/env python3
"""Generate and optionally install the macOS launchd agent to run DAILY each morning.

Usage:
    python scripts/install_launchd.py                          # print the plist without changing anything
    python scripts/install_launchd.py --install --hour 6 --minute 30
    python scripts/install_launchd.py --uninstall
"""
import argparse
import os
import platform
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
    if platform.system() != "Darwin":
        print("✗ launchd automation is only supported on macOS.")
        return 1

    parser = argparse.ArgumentParser(description="Configure daily launchd automation on macOS.")
    parser.add_argument("--hour", type=int, default=6, help="run hour (0-23, default: 6)")
    parser.add_argument("--minute", type=int, default=30, help="run minute (0-59, default: 30)")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--install", action="store_true", help="write the plist and load it into launchctl")
    actions.add_argument("--uninstall", action="store_true", help="unload and remove the plist")
    arguments = parser.parse_args()

    if not (0 <= arguments.hour <= 23 and 0 <= arguments.minute <= 59):
        print("✗ Invalid hour or minute.")
        return 1

    domain = f"gui/{os.getuid()}"
    if arguments.uninstall:
        subprocess.run(["launchctl", "bootout", domain, str(PLIST_PATH)], check=False)
        if PLIST_PATH.exists():
            PLIST_PATH.unlink()
            print(f"✓ Agent removed: {PLIST_PATH}")
        else:
            print("No agent installed.")
        return 0

    plist_bytes = build_plist(arguments.hour, arguments.minute)
    if not arguments.install:
        print(plist_bytes.decode("utf-8"))
        print(f"To install: python scripts/install_launchd.py --install --hour {arguments.hour} --minute {arguments.minute}")
        return 0

    python_bin = ROOT / ".venv" / "bin" / "python"
    if not python_bin.is_file():
        print(f"✗ Virtual environment Python not found: {python_bin}")
        print("  Create it first: python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt")
        return 1

    (ROOT / "data" / "logs").mkdir(parents=True, exist_ok=True)
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    PLIST_PATH.write_bytes(plist_bytes)
    subprocess.run(["launchctl", "bootout", domain, str(PLIST_PATH)], check=False)
    try:
        subprocess.run(["launchctl", "bootstrap", domain, str(PLIST_PATH)], check=True)
    except subprocess.CalledProcessError as error:
        print(f"✗ Failed to load launchd agent (exit code {error.returncode}).")
        return 1
    print(f"✓ launchd agent installed ({arguments.hour:02d}:{arguments.minute:02d}): {PLIST_PATH}")
    print(f"  Logs: {ROOT / 'data' / 'logs' / 'daily_job.log'}")
    wake_min = (arguments.minute - 2) % 60
    wake_hour = arguments.hour if arguments.minute >= 2 else (arguments.hour - 1) % 24
    print(f"  Optional (wake Mac on AC power before job): sudo pmset repeat wakeorpoweron MTWRFSU {wake_hour:02d}:{wake_min:02d}:00")
    return 0


if __name__ == "__main__":
    sys.exit(main())
