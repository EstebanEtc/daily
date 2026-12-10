from datetime import datetime, timezone

import pytest

from app.benchmark.sample import (
    fetch_articles, load_labels, load_sample, remove_label, review_queue, save_label, save_sample,
    select_sample,
)
from conftest import add_article

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def add_source(db, name):
    return db.execute("INSERT INTO sources (name, feed_url) VALUES (?, ?)", (name, f"https://{name}/feed")).lastrowid


def article_in(db, source_id, key, published="2026-11-20T08:00:00Z", **kwargs):
    article_id = add_article(db, key, title=f"Article {key}", published_at=published, **kwargs)
    db.execute("INSERT INTO article_sources (article_id, source_id) VALUES (?, ?)", (article_id, source_id))
    db.commit()
    return article_id


@pytest.fixture
def populated(db):
    a, b, c = add_source(db, "A"), add_source(db, "B"), add_source(db, "C")
    ids = {
        "A": [article_in(db, a, f"a{i}") for i in range(10)],
        "B": [article_in(db, b, f"b{i}") for i in range(3)],
        "C_old": [article_in(db, c, "c0", published="2026-09-01T08:00:00Z")],
        "C_undated": [article_in(db, c, "c1", published=None)],
    }
    return db, ids


def source_of(db, article_id):
    return db.execute("SELECT s.name FROM article_sources x JOIN sources s ON s.id = x.source_id WHERE x.article_id = ?", (article_id,)).fetchone()[0]


def test_round_robin_across_sources_ignores_old_and_undated(populated):
    db, ids = populated
    sample = select_sample(db, 8, days=14, now=NOW)
    assert len(sample) == len(set(sample)) == 8
    assert [source_of(db, i) for i in sample].count("B") == 3      # B est épuisée, A complète
    assert [source_of(db, i) for i in sample].count("A") == 5
    assert not set(sample) & set(ids["C_old"] + ids["C_undated"])
    assert [source_of(db, i) for i in sample[:4]] == ["A", "B", "A", "B"]  # alternance


def test_count_larger_than_available_returns_everything_eligible(populated):
    db, _ = populated
    assert len(select_sample(db, 500, days=14, now=NOW)) == 13


def test_sample_is_reproducible_and_seed_dependent(populated):
    db, _ = populated
    assert select_sample(db, 6, 14, seed=1, now=NOW) == select_sample(db, 6, 14, seed=1, now=NOW)
    assert select_sample(db, 6, 14, seed=1, now=NOW) != select_sample(db, 6, 14, seed=2, now=NOW)


def test_duplicates_are_excluded_only_the_latest_is_eligible(db):
    a = add_source(db, "A")
    db.execute("INSERT INTO story_clusters DEFAULT VALUES")
    old = article_in(db, a, "old", published="2026-11-19T08:00:00Z", cluster_id=1)
    new = article_in(db, a, "new", published="2026-11-21T08:00:00Z", cluster_id=1)
    assert select_sample(db, 10, 14, now=NOW) == [new] and old not in select_sample(db, 10, 14, now=NOW)


def test_fetch_articles_keeps_order_and_names_the_first_source(db):
    a, b = add_source(db, "A"), add_source(db, "B")
    first = article_in(db, a, "x")
    db.execute("INSERT INTO article_sources (article_id, source_id) VALUES (?, ?)", (first, b))
    second = article_in(db, b, "y")
    fetched = fetch_articles(db, [second, 9999, first])
    assert [(item["id"], item["source_name"]) for item in fetched] == [(second, "B"), (first, "A")]


def test_sample_and_labels_files_roundtrip(tmp_path):
    sample_file, labels_file = tmp_path / "b" / "sample.json", tmp_path / "b" / "labels.json"
    assert load_sample(sample_file) is None and load_labels(labels_file) == {}
    save_sample(sample_file, [3, 1, 2])
    assert load_sample(sample_file) == [3, 1, 2]
    save_label(labels_file, 3, "d")
    save_label(labels_file, 1, "n")
    save_label(labels_file, 3, "r")                      # une réponse peut être corrigée
    assert load_labels(labels_file) == {3: "r", 1: "n"}  # clés restaurées en entiers
    remove_label(labels_file, 1)
    assert load_labels(labels_file) == {3: "r"}
    assert not list(labels_file.parent.glob("*.tmp"))


def test_invalid_label_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        save_label(tmp_path / "labels.json", 1, "x")


def test_review_queue_keeps_sample_order_and_only_the_requested_label():
    sample = [5, 3, 9, 1, 7]
    labels = {1: "d", 3: "d", 5: "n", 9: "d", 99: "d"}   # 99 : étiqueté mais hors de l'échantillon
    assert review_queue(sample, labels, "d") == [3, 9, 1]
    assert review_queue(sample, labels, "n") == [5]
    assert review_queue(sample, labels, "r") == []
