#!/usr/bin/env python3
"""Start DAILY: the application (frontend + local API).

On first launch, the database is created and sources from config/sources.toml are added.
The application listens ONLY on loopback (127.0.0.1): it is not accessible from the network.

Usage (virtual environment active):
    python scripts/run.py                 # start and open http://127.0.0.1:8000
    python scripts/run.py --no-browser    # without opening the browser
    python scripts/run.py --port 8010
Stop: Ctrl+C.
"""
import argparse
import sys
import threading
import time
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from app.core.config import load_categories, load_settings, load_sources, resolve_path  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.db.migrate import migrate  # noqa: E402
from app.db.seed import sync_categories, sync_sources  # noqa: E402
from app.main import ALLOWED_HOSTS, create_app  # noqa: E402


def is_already_running(host: str, port: int) -> bool:
    """Return True if a DAILY instance is already responding on ``host:port``."""
    try:
        response = httpx.get(f"http://{host}:{port}/api/health", timeout=0.5, trust_env=False)
        return response.status_code == 200 and response.json().get("status") == "ok"
    except Exception:
        return False


def open_when_ready(host: str, port: int, url: str, timeout_seconds: float = 15.0) -> None:
    """Poll ``/api/health`` before opening the browser so a failed bind never opens an unrelated app."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if is_already_running(host, port):
            webbrowser.open(url)
            return
        time.sleep(0.25)


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the DAILY application.")
    parser.add_argument("--port", type=int, help="listening port (default: [server] port)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    arguments = parser.parse_args()

    settings = load_settings()
    host = settings["server"]["host"]
    port = settings["server"]["port"] if arguments.port is None else arguments.port
    if not (1 <= port <= 65535):
        print(f"Refused: invalid port {port!r}. Must be between 1 and 65535.")
        return 1
    if host not in ALLOWED_HOSTS:
        print(f"Refused: [server] host = {host!r}. DAILY must only listen on 127.0.0.1 (personal use, no password).")
        return 1

    has_interface = (resolve_path(settings["paths"].get("frontend_dist", "frontend/dist")) / "index.html").is_file()
    url = f"http://{host}:{port}/" if has_interface else f"http://{host}:{port}/docs"

    if is_already_running(host, port):
        print(f"DAILY is already running at {url}")
        if not arguments.no_browser:
            webbrowser.open(url)
        return 0

    connection = connect(resolve_path(settings["paths"]["database"]))
    try:
        migrate(connection)
        sync_categories(connection, load_categories())
        if connection.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 0:  # first launch only
            config = load_sources()
            added = sync_sources(connection, config["folders"], config["sources"])
            print(f"First launch: {added} initial sources added.")
    finally:
        connection.close()

    if not has_interface:
        print("Frontend is not built: python scripts/build_frontend.py (meanwhile, the API is available at /docs).")
    print(f"DAILY starting at {url}  (Ctrl+C to stop)")
    if not arguments.no_browser:
        threading.Thread(target=open_when_ready, args=(host, port, url), daemon=True).start()
    uvicorn.run(create_app(settings), host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
