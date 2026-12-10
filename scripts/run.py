#!/usr/bin/env python3
"""Lance DAILY : l'application (interface + API locale).

Au premier lancement, la base est créée et les sources de config/sources.toml sont ajoutées.
L'application n'écoute QUE sur la boucle locale (127.0.0.1) : elle n'est pas accessible depuis le réseau.

Usage (environnement virtuel actif) :
    python scripts/run.py                 # démarre et ouvre http://127.0.0.1:8000
    python scripts/run.py --no-browser    # sans ouvrir le navigateur
    python scripts/run.py --port 8010
Arrêt : Ctrl+C.
"""
import argparse
import sys
import threading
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
    """Retourne True si une instance de DAILY répond déjà sur ``host:port``."""
    try:
        response = httpx.get(f"http://{host}:{port}/api/health", timeout=0.5)
        return response.status_code == 200 and response.json().get("status") == "ok"
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Lance l'application DAILY.")
    parser.add_argument("--port", type=int, help="port d'écoute (défaut : réglage [server] port)")
    parser.add_argument("--no-browser", action="store_true", help="n'ouvre pas le navigateur")
    arguments = parser.parse_args()

    settings = load_settings()
    host, port = settings["server"]["host"], arguments.port or settings["server"]["port"]
    if host not in ALLOWED_HOSTS:
        print(f"Refusé : [server] host = {host!r}. DAILY ne doit écouter que sur 127.0.0.1 (usage personnel, sans mot de passe).")
        return 1

    has_interface = (resolve_path(settings["paths"].get("frontend_dist", "frontend/dist")) / "index.html").is_file()
    url = f"http://{host}:{port}/" if has_interface else f"http://{host}:{port}/docs"

    if is_already_running(host, port):
        print(f"DAILY est déjà lancé sur {url}")
        if not arguments.no_browser:
            webbrowser.open(url)
        return 0

    connection = connect(resolve_path(settings["paths"]["database"]))
    migrate(connection)
    sync_categories(connection, load_categories())
    if connection.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 0:  # premier lancement uniquement
        config = load_sources()
        added = sync_sources(connection, config["folders"], config["sources"])
        print(f"Premier lancement : {added} sources initiales ajoutées.")
    connection.close()

    if not has_interface:
        print("L'interface n'est pas compilée : python scripts/build_frontend.py (en attendant, l'API reste utilisable dans /docs).")
    print(f"DAILY démarre sur {url}  (Ctrl+C pour arrêter)")
    if not arguments.no_browser:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    uvicorn.run(create_app(settings), host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
