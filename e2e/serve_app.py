"""Start the application on a disposable database (isolated from personal settings): python e2e/serve_app.py <db.sqlite> <port>."""
import os
import sys
from pathlib import Path

os.environ["DAILY_IGNORE_LOCAL_SETTINGS"] = "1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import uvicorn
from app.core.config import load_settings
from app.main import create_app

db_path = Path(sys.argv[1]).resolve()
work_dir = db_path.parent
profile_copy = work_dir / "profile.md"
profile_copy.write_text((ROOT / "config" / "profile.md").read_text(encoding="utf-8"), encoding="utf-8")

settings = load_settings()
settings["collector"] = {**settings["collector"], "retry_backoff_seconds": 0, "allow_private_urls": True}
settings["ollama"] = {**settings["ollama"], "host": "http://127.0.0.1:1"}
settings["paths"] = {**settings["paths"], "archive_dir": str(work_dir / "archive")}
settings["export"] = {**settings["export"], "icloud_dir": ""}
settings["ai"] = {**settings["ai"], "profile": str(profile_copy)}

app = create_app(settings, db_path=db_path)
app.state.config_dir = work_dir
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[2]), log_level="warning")
