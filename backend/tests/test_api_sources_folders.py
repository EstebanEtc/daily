import pytest

from apihelp import add_article, add_folder, add_source, hours_ago, open_db
from app.collector.discover import discover_feed_urls
from feeds import ok, rss


@pytest.fixture
def db(api):
    connection = open_db(api)
    yield connection
    connection.close()


# ------------------------------------------------------------------ dossiers


def test_folder_lifecycle(api, db):
    first = api.post("/api/folders", json={"name": "  Sciences  "})
    assert first.status_code == 201 and first.json()["name"] == "Sciences" and first.json()["position"] == 0
    second = api.post("/api/folders", json={"name": "Actualités"}).json()
    assert second["position"] == 1
    assert [f["name"] for f in api.get("/api/folders").json()] == ["Sciences", "Actualités"]
    renamed = api.patch(f"/api/folders/{second['id']}", json={"name": "Monde", "position": 0}).json()
    assert renamed["name"] == "Monde"
    assert [f["name"] for f in api.get("/api/folders").json()][0] in ("Monde", "Sciences")
    assert api.delete(f"/api/folders/{second['id']}").status_code == 204
    assert [f["name"] for f in api.get("/api/folders").json()] == ["Sciences"]


def test_folder_validation_and_conflicts(api):
    folder = api.post("/api/folders", json={"name": "A"}).json()
    other = api.post("/api/folders", json={"name": "B"}).json()
    assert api.post("/api/folders", json={"name": "A"}).status_code == 409
    assert api.patch(f"/api/folders/{other['id']}", json={"name": "A"}).status_code == 409
    assert api.get("/api/folders").json()[1]["name"] == "B"                    # le rename refusé n'a rien changé
    for bad in ({"name": ""}, {"name": "   "}, {"name": "x" * 81}, {}, {"name": "ok", "extra": 1}):
        assert api.post("/api/folders", json=bad).status_code == 422
    assert api.patch(f"/api/folders/{folder['id']}", json={"position": -1}).status_code == 422
    assert api.patch("/api/folders/999", json={"name": "Z"}).status_code == 404
    assert api.delete("/api/folders/999").status_code == 404


def test_folder_counts_and_deleting_a_folder_keeps_its_sources_and_articles(api, db):
    folder = add_folder(db, "F")
    source = add_source(db, "S", folder_id=folder)
    add_article(db, source, "x", published=hours_ago(1))
    listed = api.get("/api/folders").json()[0]
    assert (listed["source_count"], listed["unread_count"]) == (1, 1)
    assert api.delete(f"/api/folders/{folder}").status_code == 204
    assert api.get("/api/sources").json()[0]["folder_id"] is None
    assert api.get("/api/articles").json()["items"][0]["title"] == "Article x"


# ------------------------------------------------------------------ sources


def test_create_source_and_listing_with_counts(api, db):
    folder = add_folder(db, "F")
    response = api.post("/api/sources", json={
        "feed_url": " https://nouveau.org/rss ", "name": "Nouveau", "language": "FR", "folder_id": folder,
    })
    assert response.status_code == 201
    source = response.json()
    assert (source["feed_url"], source["language"], source["folder_id"], source["is_active"]) == (
        "https://nouveau.org/rss", "fr", folder, True)
    assert (source["article_count"], source["unread_count"], source["archived_at"]) == (0, 0, None)
    add_article(db, source["id"], "x", published=hours_ago(1))
    assert api.get("/api/sources").json()[0]["unread_count"] == 1


@pytest.mark.parametrize("body", [
    {"feed_url": "ftp://x.org/feed", "name": "N"},
    {"feed_url": "javascript:alert(1)", "name": "N"},
    {"feed_url": "https://", "name": "N"},
    {"feed_url": "https://x.org/feed", "name": ""},
    {"feed_url": "https://x.org/feed", "name": "N", "language": "english"},
    {"feed_url": "https://x.org/feed", "name": "N", "folder_id": 999},
    {"feed_url": "https://x.org/feed", "name": "N", "inconnu": 1},
])
def test_invalid_sources_are_rejected(api, body):
    assert api.post("/api/sources", json=body).status_code == 422
    assert api.get("/api/sources").json() == []


def test_duplicate_feed_url_gives_a_helpful_conflict(api, db):
    existing = add_source(db, "Déjà là", feed_url="https://dup.org/feed")
    response = api.post("/api/sources", json={"feed_url": "https://dup.org/feed", "name": "Autre"})
    assert response.status_code == 409
    assert response.json()["detail"] == {"message": "cette source existe déjà", "existing_source_id": existing, "archived": False}
    api.delete(f"/api/sources/{existing}")
    detail = api.post("/api/sources", json={"feed_url": "https://dup.org/feed", "name": "Autre"}).json()["detail"]
    assert detail["archived"] is True and "restaurez" in detail["message"]


def test_patch_source_fields_and_explicit_null_folder(api, db):
    folder = add_folder(db, "F")
    source = add_source(db, "S", folder_id=folder)
    url = f"/api/sources/{source}"
    assert api.patch(url, json={"name": "Renommée", "language": "de"}).json()["name"] == "Renommée"
    assert api.patch(url, json={"is_active": False}).json()["is_active"] is False
    assert api.patch(url, json={"name": "Autre"}).json()["folder_id"] == folder           # champ absent : inchangé
    assert api.patch(url, json={"folder_id": None}).json()["folder_id"] is None            # null explicite : retiré
    assert api.patch(url, json={"language": None}).json()["language"] is None
    assert api.patch(url, json={"folder_id": 999}).status_code == 422
    assert api.patch(url, json={"feed_url": "https://autre.org"}).status_code == 422       # l'adresse n'est pas modifiable
    assert api.patch("/api/sources/999", json={"name": "X"}).status_code == 404


def test_archiving_hides_the_source_but_keeps_every_article(api, db):
    source = add_source(db, "S")
    article = add_article(db, source, "x", published=hours_ago(1))
    assert api.delete(f"/api/sources/{source}").status_code == 204
    assert api.get("/api/sources").json() == []
    archived = api.get("/api/sources", params={"include_archived": True}).json()
    assert len(archived) == 1 and archived[0]["archived_at"] and archived[0]["article_count"] == 1
    assert api.get("/api/articles").json()["items"][0]["id"] == article                      # toujours dans FEED
    first = archived[0]["archived_at"]
    api.delete(f"/api/sources/{source}")                                                       # idempotent : date conservée
    assert api.get("/api/sources", params={"include_archived": True}).json()[0]["archived_at"] == first
    assert api.patch(f"/api/sources/{source}", json={"archived": False}).json()["archived_at"] is None
    assert len(api.get("/api/sources").json()) == 1
    assert api.patch(f"/api/sources/{source}", json={"archived": True}).json()["archived_at"]
    assert api.delete("/api/sources/999").status_code == 404


# ------------------------------------------------------------------ aperçu avant ajout

FEED = "https://flux.org/rss.xml"


def feed_xml(n=5):
    return rss([{"title": f"Article {i} du flux", "link": f"https://flux.org/{i}", "description": "d" if i % 2 else None,
                 "pub": "Fri, 03 May 2024 10:00:00 GMT"} for i in range(n)], title="Mon flux")


def preview(api, url):
    return api.post("/api/sources/preview", json={"url": url})


def test_preview_of_a_feed_writes_nothing(api, db, feed_routes):
    feed_routes[FEED] = ok(feed_xml())
    result = preview(api, FEED)
    assert result.status_code == 200
    body = result.json()
    assert (body["feed_url"], body["discovered_from"], body["title"]) == (FEED, None, "Mon flux")
    assert (body["article_count"], body["with_description"], body["latest_published_at"]) == (5, 2, "2024-05-03T10:00:00Z")
    assert [s["title"] for s in body["sample"]] == ["Article 0 du flux", "Article 1 du flux", "Article 2 du flux"]
    assert body["existing_source_id"] is None
    assert db.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 0 and db.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0


def test_preview_reports_an_existing_source(api, db, feed_routes):
    existing = add_source(db, "Déjà", feed_url=FEED)
    feed_routes[FEED] = ok(feed_xml())
    assert preview(api, FEED).json()["existing_source_id"] == existing


def test_preview_discovers_the_feed_from_a_website_address(api, feed_routes):
    page = b'<html><head><link rel="alternate" type="application/rss+xml" title="RSS" href="/rss.xml"></head></html>'
    feed_routes["https://flux.org/"] = ok(page)
    feed_routes[FEED] = ok(feed_xml(3))
    body = preview(api, "https://flux.org/").json()
    assert (body["feed_url"], body["discovered_from"], body["article_count"]) == (FEED, "https://flux.org/", 3)


def test_preview_error_cases(api, feed_routes):
    assert preview(api, "ftp://flux.org/x").status_code == 422
    assert preview(api, "javascript:alert(1)").status_code == 422
    feed_routes["https://nofeed.org/"] = ok(b"<html><body>Bienvenue</body></html>")
    response = preview(api, "https://nofeed.org/")
    assert response.status_code == 422 and "aucun flux annoncé" in response.json()["detail"]
    feed_routes["https://down.org/rss"] = ok(b"", )
    assert preview(api, "https://down.org/rss").status_code == 422                       # contenu vide : pas un flux
    assert preview(api, "https://inconnu.org/rss").status_code == 502                     # 404 distant : adresse inaccessible
    feed_routes["https://broken.org/"] = ok(b'<html><link rel="alternate" type="application/rss+xml" href="/missing.xml"></html>')
    assert preview(api, "https://broken.org/").status_code == 422                         # le flux annoncé est lui-même introuvable


def test_discover_feed_urls_unit():
    html = b"""<html><head>
      <link rel="alternate" type="application/rss+xml" href="/a.xml">
      <link rel="ALTERNATE" type="application/atom+xml" href="https://autre.org/b.atom">
      <link rel="alternate" type="application/rss+xml" href="/a.xml">
      <link rel="alternate" hreflang="fr" href="/fr/">
      <link rel="stylesheet" type="text/css" href="/s.css">
      <link rel="alternate" type="application/rss+xml" href="javascript:alert(1)">
      <link rel="alternate" type="application/rss+xml">
    </head></html>"""
    assert discover_feed_urls(html, "https://site.org/page/") == ["https://site.org/a.xml", "https://autre.org/b.atom"]
    assert discover_feed_urls(b"\xff\xfe pas du html <link", "https://site.org") == []
