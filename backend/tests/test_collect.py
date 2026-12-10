"""Tests de bout en bout de la collecte : flux simulés -> base SQLite."""
import httpx
import pytest

from app.core.config import load_settings
from app.core.timeutil import utc_now_iso
from app.pipeline.collect import collect_all
from feeds import make_client, ok, rss

NO_SLEEP = lambda seconds: None  # noqa: E731
FEED_A, FEED_B, FEED_C = "https://a.org/feed", "https://b.org/feed", "https://c.org/feed"


@pytest.fixture
def settings():
    return load_settings()


def add_source(db, name, url, **columns):
    columns = {"name": name, "feed_url": url, "language": "en", **columns}
    names = ", ".join(columns)
    db.execute(f"INSERT INTO sources ({names}) VALUES ({', '.join('?' for _ in columns)})", tuple(columns.values()))
    db.commit()


def article_count(db):
    return db.execute("SELECT COUNT(*) FROM articles").fetchone()[0]


def test_first_collection_stores_articles_and_logs(db, settings):
    add_source(db, "A", FEED_A)
    content = rss([
        {"title": "Premier article du jour", "link": "https://a.org/1", "pub": "Fri, 03 May 2024 10:00:00 GMT"},
        {"title": "Second article du jour", "link": "https://a.org/2", "pub": "Fri, 03 May 2024 11:00:00 GMT"},
    ])
    client, _ = make_client({FEED_A: ok(content, etag='"e1"')})

    report = collect_all(db, client, settings, sleep=NO_SLEEP)

    assert (report.status, report.articles_new, report.feeds_failed) == ("succeeded", 2, 0)
    assert article_count(db) == 2
    run = db.execute("SELECT * FROM pipeline_runs").fetchone()
    assert (run["status"], run["feeds_total"], run["articles_new"], run["stage"]) == ("succeeded", 1, 2, "done")
    log = db.execute("SELECT * FROM fetch_logs").fetchone()
    assert (log["status"], log["new_articles"], log["run_id"]) == ("ok", 2, run["id"])
    source = db.execute("SELECT * FROM sources").fetchone()
    assert (source["etag"], source["last_status"], source["consecutive_failures"]) == ('"e1"', "ok", 0)
    assert source["last_fetched_at"] is not None


def test_second_collection_creates_no_duplicates(db, settings):
    add_source(db, "A", FEED_A)
    content = rss([{"title": "Un article assez long", "link": "https://a.org/1?utm_source=rss"}])
    client, _ = make_client({FEED_A: ok(content)})
    collect_all(db, client, settings, sleep=NO_SLEEP)
    report = collect_all(db, client, settings, sleep=NO_SLEEP)
    assert article_count(db) == 1
    assert report.articles_new == 0 and report.sources[0].stats.unchanged == 1
    assert db.execute("SELECT COUNT(*) FROM article_sources").fetchone()[0] == 1


def test_304_leaves_everything_untouched_and_keeps_etag(db, settings):
    add_source(db, "A", FEED_A, etag='"e1"')
    client, received = make_client({FEED_A: httpx.Response(304)})
    report = collect_all(db, client, settings, sleep=NO_SLEEP)
    assert report.sources[0].status == "not_modified" and article_count(db) == 0
    assert received[0].headers["if-none-match"] == '"e1"'
    source = db.execute("SELECT etag, last_status FROM sources").fetchone()
    assert (source["etag"], source["last_status"]) == ('"e1"', "not_modified")


def test_a_failing_source_does_not_block_the_others(db, settings):
    add_source(db, "A", FEED_A)
    add_source(db, "B", FEED_B)
    add_source(db, "C", FEED_C)
    client, _ = make_client({
        FEED_A: ok(rss([{"title": "Article de la source A", "link": "https://a.org/1"}])),
        FEED_B: httpx.Response(404),
        FEED_C: ok(b"<html>Access denied</html>"),
    })
    report = collect_all(db, client, settings, sleep=NO_SLEEP)
    assert [r.status for r in report.sources] == ["ok", "error", "error"]
    assert report.status == "succeeded" and report.feeds_failed == 2 and article_count(db) == 1
    failures = {r["name"]: r["consecutive_failures"] for r in db.execute("SELECT name, consecutive_failures FROM sources")}
    assert failures == {"A": 0, "B": 1, "C": 1}
    assert db.execute("SELECT COUNT(*) FROM fetch_logs WHERE status = 'error'").fetchone()[0] == 2


def test_run_fails_only_when_every_source_fails(db, settings):
    add_source(db, "A", FEED_A)
    client, _ = make_client({FEED_A: httpx.ConnectError("hors ligne")})
    report = collect_all(db, client, settings, sleep=NO_SLEEP)
    assert report.status == "failed"
    assert db.execute("SELECT status FROM pipeline_runs").fetchone()[0] == "failed"


def test_unparsable_feed_does_not_store_its_etag(db, settings):
    add_source(db, "A", FEED_A)
    client, _ = make_client({FEED_A: ok(b"<html>captcha</html>", etag='"mauvais"')})
    collect_all(db, client, settings, sleep=NO_SLEEP)
    assert db.execute("SELECT etag FROM sources").fetchone()[0] is None  # sinon le prochain passage recevrait un 304


def test_inactive_and_archived_sources_are_skipped(db, settings):
    add_source(db, "Inactive", FEED_A, is_active=0)
    add_source(db, "Archivée", FEED_B, archived_at=utc_now_iso())
    client, received = make_client({})
    report = collect_all(db, client, settings, sleep=NO_SLEEP)
    assert report.sources == [] and received == []


def test_same_article_in_two_feeds_is_one_row_with_two_links(db, settings):
    add_source(db, "A", FEED_A)
    add_source(db, "B", FEED_B)
    item = {"title": "Découverte importante en physique quantique", "pub": "Fri, 03 May 2024 10:00:00 GMT"}
    client, _ = make_client({
        FEED_A: ok(rss([{**item, "link": "https://nature.org/x?utm_source=a"}])),
        FEED_B: ok(rss([{**item, "link": "http://nature.org/x/"}])),
    })
    report = collect_all(db, client, settings, sleep=NO_SLEEP)
    assert article_count(db) == 1
    assert db.execute("SELECT COUNT(*) FROM article_sources").fetchone()[0] == 2
    assert (report.sources[0].stats.created, report.sources[1].stats.linked) == (1, 1)
    assert db.execute("SELECT cluster_id FROM articles").fetchone()[0] is None  # même article, pas « même sujet »


def test_same_story_on_different_urls_is_clustered_and_latest_is_representative(db, settings):
    add_source(db, "A", FEED_A)
    add_source(db, "B", FEED_B)
    title = "Le sommet sur le climat s'ouvre à Dubaï"
    client, _ = make_client({
        FEED_A: ok(rss([{"title": title, "link": "https://a.org/sommet", "pub": "Fri, 03 May 2024 08:00:00 GMT"}])),
        FEED_B: ok(rss([{"title": title.upper() + " !", "link": "https://b.org/sommet", "pub": "Fri, 03 May 2024 12:00:00 GMT"}])),
    })
    report = collect_all(db, client, settings, sleep=NO_SLEEP)
    assert article_count(db) == 2  # rien n'est supprimé
    assert report.sources[1].stats.clustered == 1
    rows = db.execute("SELECT canonical_url, cluster_id, dedup_method FROM articles ORDER BY id").fetchall()
    assert rows[0]["cluster_id"] == rows[1]["cluster_id"] is not None
    assert {r["dedup_method"] for r in rows} == {"title_exact"}
    representative = db.execute(
        "SELECT a.canonical_url FROM v_article_representative v JOIN articles a ON a.id = v.article_id"
    ).fetchall()
    assert [r[0] for r in representative] == ["https://b.org/sommet"]  # le dernier paru


def test_old_representative_never_replaces_a_newer_one(db, settings):
    """Même sujet collecté dans l'ordre inverse de parution : le plus récent reste représentant."""
    add_source(db, "A", FEED_A)
    add_source(db, "B", FEED_B)
    title = "Accord historique signé entre les deux pays voisins"
    client, _ = make_client({
        FEED_A: ok(rss([{"title": title, "link": "https://a.org/recent", "pub": "Fri, 03 May 2024 18:00:00 GMT"}])),
        FEED_B: ok(rss([{"title": title, "link": "https://b.org/ancien", "pub": "Fri, 03 May 2024 07:00:00 GMT"}])),
    })
    collect_all(db, client, settings, sleep=NO_SLEEP)
    urls = [r[0] for r in db.execute(
        "SELECT a.canonical_url FROM v_article_representative v JOIN articles a ON a.id = v.article_id")]
    assert urls == ["https://a.org/recent"]


def test_title_dedup_guards(db, settings):
    add_source(db, "A", FEED_A)
    client, _ = make_client({FEED_A: ok(rss([
        {"title": "Morning briefing", "link": "https://a.org/m1", "pub": "Fri, 03 May 2024 07:00:00 GMT"},
        {"title": "Morning briefing", "link": "https://a.org/m2", "pub": "Fri, 03 May 2024 07:30:00 GMT"},
        {"title": "Le point sur la situation au Proche-Orient", "link": "https://a.org/p1", "pub": "Mon, 29 Apr 2024 07:00:00 GMT"},
        {"title": "Le point sur la situation au Proche-Orient", "link": "https://a.org/p2", "pub": "Fri, 03 May 2024 07:00:00 GMT"},
    ]))})
    collect_all(db, client, settings, sleep=NO_SLEEP)
    assert article_count(db) == 4
    # titre de 2 mots : jamais regroupé ; même titre à 4 jours d'écart : jamais regroupé
    assert db.execute("SELECT COUNT(*) FROM articles WHERE cluster_id IS NOT NULL").fetchone()[0] == 0


def test_two_clusters_are_merged_when_a_bridging_article_arrives(db, settings):
    """A,B (1er mai) et D,C (5 mai) forment deux sujets distincts (écart > 72 h) ;
    l'article E (3 mai) est proche des deux groupes : ils fusionnent en un seul sujet."""
    from app.pipeline.dedup import assign_title_cluster

    window = settings["dedup"]["title_window_hours"]
    key = "les negociations reprennent ce matin a geneve"

    def arrive(name, published):
        article_id = db.execute(
            "INSERT INTO articles (url_hash, canonical_url, title, title_key, published_at)"
            " VALUES (?, ?, 'Les négociations reprennent ce matin à Genève', ?, ?)",
            (name, f"https://x.org/{name}", key, published),
        ).lastrowid
        assign_title_cluster(db, article_id, 4, window)
        return article_id

    def clusters():
        return {r[0] for r in db.execute("SELECT cluster_id FROM articles") if r[0] is not None}

    a = arrive("a", "2024-05-01T00:00:00Z")
    assert clusters() == set()                       # seul : aucun regroupement
    arrive("b", "2024-05-01T12:00:00Z")
    arrive("d", "2024-05-05T00:00:00Z")              # 96 h après A, 84 h après B : trop loin
    arrive("c", "2024-05-05T06:00:00Z")
    assert len(clusters()) == 2
    assert db.execute("SELECT COUNT(*) FROM story_clusters").fetchone()[0] == 2

    arrive("e", "2024-05-03T00:00:00Z")              # à moins de 72 h des quatre autres
    assert len(clusters()) == 1
    assert db.execute("SELECT COUNT(*) FROM story_clusters").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM articles WHERE cluster_id IS NULL").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 5   # rien n'est perdu
    assert a  # (A reste en base)


def test_feed_correction_updates_the_row_but_never_the_date_nor_with_blank_values(db, settings):
    add_source(db, "A", FEED_A)
    first = rss([{"title": "Titre provisoire de l'article", "link": "https://a.org/1",
                  "description": "Description d'origine", "pub": "Fri, 03 May 2024 10:00:00 GMT"}])
    second = rss([{"title": "Titre corrigé de l'article", "link": "https://a.org/1",
                   "pub": "Sat, 04 May 2024 10:00:00 GMT"}])  # date « rafraîchie », description absente
    client, _ = make_client({FEED_A: ok(first)})
    collect_all(db, client, settings, sleep=NO_SLEEP)
    client, _ = make_client({FEED_A: ok(second)})
    report = collect_all(db, client, settings, sleep=NO_SLEEP)

    row = db.execute("SELECT title, title_key, description, published_at FROM articles").fetchone()
    assert row["title"] == "Titre corrigé de l'article"
    assert row["title_key"] == "titre corrige de l article"
    assert row["description"] == "Description d'origine"       # une valeur absente n'efface rien
    assert row["published_at"] == "2024-05-03T10:00:00Z"        # la date de parution ne bouge pas
    assert report.sources[0].stats.updated == 1
    assert db.execute("SELECT COUNT(*) FROM articles_fts WHERE articles_fts MATCH 'corrige'").fetchone()[0] == 1


def test_skipped_entries_are_reported_in_the_log(db, settings):
    add_source(db, "A", FEED_A)
    client, _ = make_client({FEED_A: ok(rss([
        {"title": "Sans lien valide ici", "description": "x"},
        {"title": "Article correct et complet", "link": "https://a.org/ok"},
    ]))})
    collect_all(db, client, settings, sleep=NO_SLEEP)
    log = db.execute("SELECT status, error FROM fetch_logs").fetchone()
    assert log["status"] == "ok" and "sans lien" in log["error"]


def test_articles_are_never_deleted_when_a_source_is_archived(db, settings):
    add_source(db, "A", FEED_A)
    client, _ = make_client({FEED_A: ok(rss([{"title": "Article conservé pour toujours", "link": "https://a.org/1"}]))})
    collect_all(db, client, settings, sleep=NO_SLEEP)
    db.execute("UPDATE sources SET archived_at = ?", (utc_now_iso(),))
    db.commit()
    collect_all(db, client, settings, sleep=NO_SLEEP)
    assert article_count(db) == 1


def test_a_source_answering_200_with_an_empty_body_does_not_stop_the_others(db, settings):
    """Régression : le corps vide d'une source faisait échouer TOUT le run au lieu de seulement cette source."""
    add_source(db, "Vide", FEED_A)
    add_source(db, "Bonne", FEED_B)
    client, _ = make_client({
        FEED_A: ok(b""),
        FEED_B: ok(rss([{"title": "Article de la bonne source", "link": "https://b.org/1"}])),
    })
    report = collect_all(db, client, settings, sleep=NO_SLEEP)
    assert [r.status for r in report.sources] == ["error", "ok"]
    assert report.status == "succeeded" and article_count(db) == 1


def test_collect_can_be_limited_to_some_sources_and_reuse_a_precreated_run(db, settings):
    from app.pipeline.collect import create_run

    add_source(db, "A", FEED_A)
    add_source(db, "B", FEED_B)
    client, received = make_client({
        FEED_A: ok(rss([{"title": "Article de la source A", "link": "https://a.org/1"}])),
        FEED_B: ok(rss([{"title": "Article de la source B", "link": "https://b.org/1"}])),
    })
    run_id = create_run(db, "manual", source_ids=[2])
    assert db.execute("SELECT feeds_total FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()[0] == 1
    report = collect_all(db, client, settings, sleep=NO_SLEEP, run_id=run_id, source_ids=[2])
    assert report.run_id == run_id and [r.name for r in report.sources] == ["B"]
    assert [str(r.url) for r in received] == [FEED_B]
    assert db.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0] == 1        # pas de second run créé
