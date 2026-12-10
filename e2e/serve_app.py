"""Lance l'application sur une base jetable : python e2e/serve_app.py <base.db> <port>."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import uvicorn
from app.core.config import load_settings
from app.main import create_app
settings = load_settings()
settings["collector"]["retry_backoff_seconds"] = 0
uvicorn.run(create_app(settings, db_path=sys.argv[1]), host="127.0.0.1", port=int(sys.argv[2]), log_level="warning")
