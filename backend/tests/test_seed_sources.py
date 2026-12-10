from app.core.config import load_sources
from app.db.seed import sync_sources


def test_initial_sources_are_valid():
    config = load_sources()
    urls = [source["feed_url"] for source in config["sources"]]
    assert len(urls) == len(set(urls)) == 8
    assert all(url.startswith("https://") for url in urls)
    assert {source["folder"] for source in config["sources"]} <= set(config["folders"])
    assert not any("arxiv" in url for url in urls)  # décision : arXiv abandonné


def test_sync_sources_inserts_folders_and_sources(db):
    config = load_sources()
    assert sync_sources(db, config["folders"], config["sources"]) == 8
    assert db.execute("SELECT COUNT(*) FROM folders").fetchone()[0] == 3
    row = db.execute(
        "SELECT s.language, f.name AS folder FROM sources s JOIN folders f ON f.id = s.folder_id"
        " WHERE s.name = 'Le Monde International'"
    ).fetchone()
    assert (row["language"], row["folder"]) == ("fr", "Actualités")


def test_sync_sources_is_idempotent_and_respects_user_changes(db):
    config = load_sources()
    sync_sources(db, config["folders"], config["sources"])
    db.execute("UPDATE sources SET is_active = 0, archived_at = '2026-01-01T00:00:00Z' WHERE name = 'BBC World'")
    db.commit()
    assert sync_sources(db, config["folders"], config["sources"]) == 0
    row = db.execute("SELECT is_active, archived_at FROM sources WHERE name = 'BBC World'").fetchone()
    assert (row["is_active"], row["archived_at"]) == (0, "2026-01-01T00:00:00Z")  # jamais réactivée
    assert db.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 8
