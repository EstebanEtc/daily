#!/usr/bin/env python3
"""Run the full daily job: RSS fetch -> Ollama evaluation -> DAILY recap -> iCloud export.

Usage (virtual environment active or via launchd):
    python scripts/daily_job.py
    python scripts/daily_job.py --no-evaluate
    python scripts/daily_job.py --no-generate
    python scripts/daily_job.py --no-wait-network
"""
import argparse
import socket
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import load_settings, resolve_path  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.pipeline.daily_job import run_daily_job  # noqa: E402
from app.pipeline.lock import PipelineFileLock  # noqa: E402


def _active_source_hosts(db_path: Path) -> list[str]:
    if not db_path.is_file():
        return []
    connection = connect(db_path)
    try:
        rows = connection.execute(
            "SELECT feed_url FROM sources WHERE is_active = 1 AND archived_at IS NULL LIMIT 5"
        ).fetchall()
    except Exception:
        return []
    finally:
        connection.close()
    hosts: list[str] = []
    for row in rows:
        host = urlsplit(row["feed_url"]).hostname
        if host and host not in hosts:
            hosts.append(host)
    return hosts[:3]


def _can_resolve(host: str, timeout: float = 3.0) -> bool:
    """Resolve ``host`` in a daemon thread so OS DNS stalls cannot exceed ``timeout``."""
    ok = False
    done = threading.Event()

    def lookup() -> None:
        nonlocal ok
        try:
            socket.getaddrinfo(host, 443)
            ok = True
        except OSError:
            pass
        finally:
            done.set()

    threading.Thread(target=lookup, daemon=True).start()
    return done.wait(timeout=max(0.0, timeout)) and ok


def wait_for_network(hosts: list[str], timeout_seconds: float = 45.0, interval: float = 3.0) -> bool:
    """Briefly wait for DNS/network recovery (useful when the Mac wakes before Wi-Fi reconnects)."""
    if not hosts:
        return True
    deadline = time.monotonic() + timeout_seconds
    while True:
        for host in hosts:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            if _can_resolve(host, timeout=min(3.0, remaining)):
                return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(interval, remaining))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the DAILY automated pipeline.")
    parser.add_argument("--no-evaluate", action="store_true", help="skip the AI evaluation step")
    parser.add_argument("--no-generate", action="store_true", help="do not generate the DAILY issue")
    parser.add_argument("--no-wait-network", action="store_true", help="do not wait for network at startup")
    arguments = parser.parse_args()

    settings = load_settings()
    db_path = resolve_path(settings["paths"]["database"])
    lock = PipelineFileLock(db_path)

    if not lock.acquire():
        print(f"[{datetime.now().isoformat(timespec='seconds')}] Another run is already in progress, skipping.")
        return 0

    try:
        if not arguments.no_wait_network:
            hosts = _active_source_hosts(db_path)
            if hosts and not wait_for_network(hosts):
                print(f"[{datetime.now().isoformat(timespec='seconds')}] Network unavailable after waiting, attempting fetch anyway.", flush=True)

        stamp = datetime.now().isoformat(timespec="seconds")
        print(f"[{stamp}] Starting DAILY job...", flush=True)
        report = run_daily_job(
            settings,
            evaluate=not arguments.no_evaluate,
            generate=not arguments.no_generate,
        )
        print(
            f"[{datetime.now().isoformat(timespec='seconds')}] Done: "
            f"collect={report.collect_status}, new={report.articles_new}, "
            f"evaluated={report.articles_evaluated} (relevant={report.articles_relevant}), "
            f"daily={report.issue_date or 'none'}, icloud={report.exported_path or 'no'}",
            flush=True,
        )
        if report.note:
            print(f"  Note: {report.note}", flush=True)
        return 1 if report.collect_status == "failed" else 0
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
