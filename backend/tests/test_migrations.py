import sqlite3

import pytest

from app.db.connection import connect
from app.db.migrate import current_version, migrate

EXPECTED_TABLES = {
    "folders", "sources", "pipeline_runs", "fetch_logs", "story_clusters", "articles",
    "article_sources", "categories", "editorial_profiles", "ai_evaluations",
    "article_overrides", "article_state", "daily_issues", "daily_issue_items",
    "app_settings", "articles_fts",
}


def test_migrations_create_all_tables():
    connection = connect(":memory:")
    assert migrate(connection) == 3
    names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert EXPECTED_TABLES <= names


def test_migrations_are_idempotent():
    connection = connect(":memory:")
    migrate(connection)
    assert migrate(connection) == 3
    assert current_version(connection) == 3


def test_failed_migration_is_rolled_back(tmp_path):
    (tmp_path / "0001_ok.sql").write_text("CREATE TABLE a (id INTEGER);")
    (tmp_path / "0002_bad.sql").write_text("CREATE TABLE b (id INTEGER); CREATE TABLE a (id INTEGER);")
    connection = connect(":memory:")
    with pytest.raises(sqlite3.Error):
        migrate(connection, tmp_path)
    assert current_version(connection) == 1
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "b" not in tables  # la migration 0002 a été annulée en entier


def test_foreign_keys_are_enforced(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO article_state (article_id) VALUES (999)")


def test_collection_columns_exist(db):
    columns = {row["name"] for row in db.execute("PRAGMA table_info(articles)")}
    assert {"title_key", "image_url"} <= columns


def test_evaluation_columns_exist(db):
    assert "input_hash" in {row["name"] for row in db.execute("PRAGMA table_info(ai_evaluations)")}
    assert {"articles_to_evaluate", "note"} <= {row["name"] for row in db.execute("PRAGMA table_info(pipeline_runs)")}
