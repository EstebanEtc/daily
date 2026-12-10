"""Outils de test de l'API : écrire directement dans la base de l'application de test."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.timeutil import ISO_FORMAT
from app.db.connection import connect


def open_db(api):
    return connect(api.app_instance.state.db_path)


def hours_ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime(ISO_FORMAT)


def add_folder(db, name):
    cursor = db.execute("INSERT INTO folders (name, position) VALUES (?, 0)", (name,))
    db.commit()
    return cursor.lastrowid


def add_source(db, name, feed_url=None, folder_id=None, **columns):
    columns = {"name": name, "feed_url": feed_url or f"https://{name.lower().replace(' ', '')}.org/feed",
               "folder_id": folder_id, "language": "en", **columns}
    cursor = db.execute(
        f"INSERT INTO sources ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})", tuple(columns.values())
    )
    db.commit()
    return cursor.lastrowid


def add_article(db, source_id, key, title=None, published=None, description=None, cluster_id=None, extra_sources=()):
    """Insère un article lié à ``source_id`` (et à ``extra_sources``). ``published`` : ISO ou None."""
    title = title or f"Article {key}"
    cursor = db.execute(
        "INSERT INTO articles (url_hash, canonical_url, title, description, published_at, cluster_id)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (f"hash-{key}", f"https://exemple.org/{key}", title, description, published, cluster_id),
    )
    for source in (source_id, *extra_sources):
        db.execute("INSERT INTO article_sources (article_id, source_id) VALUES (?, ?)", (cursor.lastrowid, source))
    db.commit()
    return cursor.lastrowid


def add_cluster(db):
    cursor = db.execute("INSERT INTO story_clusters DEFAULT VALUES")
    db.commit()
    return cursor.lastrowid


def ids(response):
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]
