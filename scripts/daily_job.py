#!/usr/bin/env python3
"""Exécute la tâche quotidienne complète : collecte RSS -> évaluation Ollama -> Récap DAILY -> export iCloud.

Usage (environnement virtuel actif ou via launchd) :
    python scripts/daily_job.py
    python scripts/daily_job.py --no-evaluate
    python scripts/daily_job.py --no-generate
    python scripts/daily_job.py --no-wait-network
"""
import argparse
import socket
import sys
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


def wait_for_network(hosts: list[str], timeout_seconds: float = 45.0, interval: float = 3.0) -> bool:
    """Attend brièvement le retour DNS/réseau (utile au réveil du Mac avant reconnexion Wi-Fi)."""
    if not hosts:
        return True
    deadline = time.monotonic() + timeout_seconds
    while True:
        for host in hosts:
            try:
                socket.getaddrinfo(host, 443)
                return True
            except OSError:
                continue
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


def main() -> int:
    parser = argparse.ArgumentParser(description="Exécute la chaîne quotidienne DAILY.")
    parser.add_argument("--no-evaluate", action="store_true", help="ignore l'étape d'évaluation IA")
    parser.add_argument("--no-generate", action="store_true", help="ne génère pas le numéro DAILY")
    parser.add_argument("--no-wait-network", action="store_true", help="ne pas attendre le réseau au démarrage")
    arguments = parser.parse_args()

    settings = load_settings()
    db_path = resolve_path(settings["paths"]["database"])
    lock = PipelineFileLock(db_path)

    if not lock.acquire():
        print(f"[{datetime.now().isoformat(timespec='seconds')}] Exécution déjà en cours, abandon.")
        return 0

    try:
        if not arguments.no_wait_network:
            hosts = _active_source_hosts(db_path)
            if hosts and not wait_for_network(hosts):
                print(f"[{datetime.now().isoformat(timespec='seconds')}] Réseau indisponible après attente, tentative de collecte tout de même.", flush=True)

        stamp = datetime.now().isoformat(timespec="seconds")
        print(f"[{stamp}] Démarrage du job quotidien DAILY...", flush=True)
        report = run_daily_job(
            settings,
            evaluate=not arguments.no_evaluate,
            generate=not arguments.no_generate,
        )
        print(
            f"[{datetime.now().isoformat(timespec='seconds')}] Terminé : "
            f"collecte={report.collect_status}, nouveaux={report.articles_new}, "
            f"évalués={report.articles_evaluated} (pertinents={report.articles_relevant}), "
            f"daily={report.issue_date or 'aucun'}, icloud={report.exported_path or 'non'}",
            flush=True,
        )
        if report.note:
            print(f"  Note : {report.note}", flush=True)
        return 1 if report.collect_status == "failed" else 0
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
