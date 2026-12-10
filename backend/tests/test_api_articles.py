import pytest

from apihelp import add_article, add_cluster, add_folder, add_source, hours_ago, ids, open_db


@pytest.fixture
def db(api):
    connection = open_db(api)
    yield connection
    connection.close()


def test_list_is_newest_first_with_all_fields(api, db):
    source = add_source(db, "Source A")
    old = add_article(db, source, "old", published=hours_ago(30), description="Texte original")
    new = add_article(db, source, "new", published=hours_ago(1))
    undated = add_article(db, source, "undated", published=None)        # trié d'après sa date de première vue
    response = api.get("/api/articles")
    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["id"] for item in items] == [undated, new, old]
    assert items[2] == {
        "id": old, "title": "Article old", "description": "Texte original", "url": "https://exemple.org/old",
        "published_at": items[2]["published_at"], "first_seen_at": items[2]["first_seen_at"], "image_url": None,
        "author": None, "language": None, "sources": [{"id": source, "name": "Source A"}],
        "is_read": False, "is_favorite": False, "cluster_id": None, "duplicates_count": 0,
    }
    assert response.json()["next_cursor"] is None


def test_pagination_never_repeats_or_skips_even_when_new_articles_arrive(api, db):
    source = add_source(db, "A")
    created = [add_article(db, source, f"a{i}", published=hours_ago(10 + i)) for i in range(7)]  # a0 le plus récent
    first = api.get("/api/articles", params={"limit": 3}).json()
    assert [i["id"] for i in first["items"]] == created[:3] and first["next_cursor"]
    add_article(db, source, "breaking", published=hours_ago(0.1))                  # arrive entre deux pages
    second = api.get("/api/articles", params={"limit": 3, "cursor": first["next_cursor"]}).json()
    assert [i["id"] for i in second["items"]] == created[3:6]
    third = api.get("/api/articles", params={"limit": 3, "cursor": second["next_cursor"]}).json()
    assert [i["id"] for i in third["items"]] == created[6:] and third["next_cursor"] is None


def test_same_date_articles_paginate_without_loss(api, db):
    source = add_source(db, "A")
    same = hours_ago(5)
    created = [add_article(db, source, f"s{i}", published=same) for i in range(5)]
    seen, cursor = [], None
    while True:
        page = api.get("/api/articles", params={"limit": 2, **({"cursor": cursor} if cursor else {})}).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == sorted(created, reverse=True)


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"cursor": "n'importe quoi"}, {"period": "1y"}])
def test_invalid_parameters_are_rejected(api, params):
    assert api.get("/api/articles", params=params).status_code == 422


def test_filters_source_folder_unread_favorites_and_period(api, db):
    folder = add_folder(db, "Sciences")
    s1, s2, s3 = add_source(db, "S1", folder_id=folder), add_source(db, "S2", folder_id=folder), add_source(db, "S3")
    a1 = add_article(db, s1, "a1", published=hours_ago(2))
    a2 = add_article(db, s2, "a2", published=hours_ago(24 * 3))
    a3 = add_article(db, s3, "a3", published=hours_ago(24 * 20))
    a4 = add_article(db, s3, "a4", published=hours_ago(24 * 60))
    assert ids(api.get("/api/articles", params={"source_id": s3})) == [a3, a4]
    assert ids(api.get("/api/articles", params={"folder_id": folder})) == [a1, a2]
    assert ids(api.get("/api/articles", params={"period": "24h"})) == [a1]
    assert ids(api.get("/api/articles", params={"period": "7d"})) == [a1, a2]
    assert ids(api.get("/api/articles", params={"period": "30d"})) == [a1, a2, a3]
    api.patch(f"/api/articles/{a1}/state", json={"is_read": True})
    api.patch(f"/api/articles/{a4}/state", json={"is_favorite": True})
    assert ids(api.get("/api/articles", params={"unread": True})) == [a2, a3, a4]
    assert ids(api.get("/api/articles", params={"favorites": True})) == [a4]
    assert ids(api.get("/api/articles", params={"unread": True, "source_id": s3, "period": "30d"})) == [a3]


def test_duplicates_are_hidden_by_default_but_never_lost(api, db):
    source = add_source(db, "A")
    cluster = add_cluster(db)
    old = add_article(db, source, "old", published=hours_ago(20), cluster_id=cluster)
    new = add_article(db, source, "new", published=hours_ago(2), cluster_id=cluster)
    alone = add_article(db, source, "alone", published=hours_ago(10))
    default = api.get("/api/articles").json()["items"]
    assert [i["id"] for i in default] == [new, alone] and default[0]["duplicates_count"] == 1
    assert ids(api.get("/api/articles", params={"include_duplicates": True})) == [new, alone, old]
    detail = api.get(f"/api/articles/{new}").json()
    assert [d["id"] for d in detail["duplicates"]] == [old]
    assert detail["duplicates"][0]["sources"] == [{"id": source, "name": "A"}]
    assert api.get(f"/api/articles/{alone}").json()["duplicates"] == []


def test_articles_of_archived_or_inactive_sources_stay_in_the_feed(api, db):
    source = add_source(db, "Archivée", archived_at=hours_ago(1), is_active=0)
    article = add_article(db, source, "x", published=hours_ago(3))
    assert ids(api.get("/api/articles")) == [article]


def test_article_published_by_two_sources_lists_both(api, db):
    a, b = add_source(db, "A"), add_source(db, "B")
    article = add_article(db, a, "x", published=hours_ago(1), extra_sources=(b,))
    item = api.get("/api/articles").json()["items"][0]
    assert [s["name"] for s in item["sources"]] == ["A", "B"]
    assert ids(api.get("/api/articles", params={"source_id": b})) == [article]


# ------------------------------------------------------------------ recherche


def test_search_is_accent_and_case_insensitive_with_prefix_matching(api, db):
    s = add_source(db, "A")
    star = add_article(db, s, "1", title="Une étoile à neutrons record", published=hours_ago(1))
    hole = add_article(db, s, "2", title="Trou noir supermassif", description="Observé avec une précision inédite", published=hours_ago(2))
    assert ids(api.get("/api/articles", params={"q": "ETOILE"})) == [star]
    assert ids(api.get("/api/articles", params={"q": "neutr"})) == [star]              # préfixe
    assert ids(api.get("/api/articles", params={"q": "trou  NOIR"})) == [hole]         # plusieurs mots
    assert ids(api.get("/api/articles", params={"q": "precision"})) == [hole]          # dans la description
    assert ids(api.get("/api/articles", params={"q": "inexistant"})) == []


@pytest.mark.parametrize("query", ['"', "''", "NEAR(a b", "a AND", "x:y*", "(((", "title:\"a\" OR", "*", "-"])
def test_search_with_special_characters_never_crashes(api, db, query):
    add_article(db, add_source(db, "A"), "1", title="Titre quelconque", published=hours_ago(1))
    assert api.get("/api/articles", params={"q": query}).status_code == 200


def test_search_operators_typed_by_the_user_are_plain_words(api, db):
    s = add_source(db, "A")
    only_or = add_article(db, s, "1", title="Le mot OR dans un titre", published=hours_ago(1))
    add_article(db, s, "2", title="Autre sujet sans rapport", published=hours_ago(2))
    assert ids(api.get("/api/articles", params={"q": "OR"})) == [only_or]


def test_search_combines_with_filters_and_pagination(api, db):
    a, b = add_source(db, "A"), add_source(db, "B")
    matching = [add_article(db, a, f"m{i}", title=f"Quantique épisode {i}", published=hours_ago(i + 1)) for i in range(5)]
    add_article(db, b, "other", title="Quantique chez B", published=hours_ago(1))
    add_article(db, a, "noise", title="Rien à voir", published=hours_ago(1))
    first = api.get("/api/articles", params={"q": "quantique", "source_id": a, "limit": 2}).json()
    assert [i["id"] for i in first["items"]] == matching[:2]
    rest = api.get("/api/articles", params={"q": "quantique", "source_id": a, "limit": 10, "cursor": first["next_cursor"]})
    assert ids(rest) == matching[2:]


def test_blank_or_wordless_search_behaviour(api, db):
    article = add_article(db, add_source(db, "A"), "1", published=hours_ago(1))
    assert ids(api.get("/api/articles", params={"q": "   "})) == [article]      # champ vide : pas de filtre
    assert ids(api.get("/api/articles", params={"q": "***"})) == []             # aucun mot : aucun résultat


def test_search_follows_a_corrected_title(api, db):
    s = add_source(db, "A")
    article = add_article(db, s, "1", title="Titre provisoire", published=hours_ago(1))
    db.execute("UPDATE articles SET title = 'Titre définitif' WHERE id = ?", (article,))
    db.commit()
    assert ids(api.get("/api/articles", params={"q": "provisoire"})) == []
    assert ids(api.get("/api/articles", params={"q": "definitif"})) == [article]


# ------------------------------------------------------------------ détail, état


def test_unknown_article_is_404(api):
    assert api.get("/api/articles/999").status_code == 404
    assert api.patch("/api/articles/999/state", json={"is_read": True}).status_code == 404


def test_read_and_favorite_state_roundtrip_keeps_dates(api, db):
    article = add_article(db, add_source(db, "A"), "1", published=hours_ago(1))
    assert api.patch(f"/api/articles/{article}/state", json={"is_read": True}).json() == {"is_read": True, "is_favorite": False}
    first_read_at = db.execute("SELECT read_at FROM article_state WHERE article_id = ?", (article,)).fetchone()[0]
    assert first_read_at
    assert api.patch(f"/api/articles/{article}/state", json={"is_favorite": True}).json() == {"is_read": True, "is_favorite": True}
    row = db.execute("SELECT * FROM article_state WHERE article_id = ?", (article,)).fetchone()
    assert row["read_at"] == first_read_at and row["favorited_at"]                    # la date de lecture ne bouge pas
    assert api.patch(f"/api/articles/{article}/state", json={"is_read": False}).json() == {"is_read": False, "is_favorite": True}
    row = db.execute("SELECT * FROM article_state WHERE article_id = ?", (article,)).fetchone()
    assert row["read_at"] is None and row["favorited_at"]
    detail = api.get(f"/api/articles/{article}").json()
    assert (detail["is_read"], detail["is_favorite"]) == (False, True)


@pytest.mark.parametrize("body", [{}, {"is_read": None}, {"is_read": True, "extra": 1}, {"is_read": "oui"}])
def test_invalid_state_patch_is_rejected(api, db, body):
    article = add_article(db, add_source(db, "A"), "1", published=hours_ago(1))
    assert api.patch(f"/api/articles/{article}/state", json=body).status_code == 422


# ------------------------------------------------------------------ tout marquer comme lu


def test_mark_read_requires_an_explicit_scope(api):
    assert api.post("/api/articles/mark-read", json={}).status_code == 422
    assert api.post("/api/articles/mark-read", json={"all": False}).status_code == 422
    assert api.post("/api/articles/mark-read", json={"source_id": 1, "bogus": 1}).status_code == 422


def test_mark_read_by_source_folder_period_and_all(api, db):
    folder = add_folder(db, "F")
    s1, s2 = add_source(db, "S1", folder_id=folder), add_source(db, "S2")
    a1 = add_article(db, s1, "a1", published=hours_ago(2))
    a2 = add_article(db, s1, "a2", published=hours_ago(24 * 10))
    a3 = add_article(db, s2, "a3", published=hours_ago(3))
    unread = lambda: ids(api.get("/api/articles", params={"unread": True}))  # noqa: E731

    assert api.post("/api/articles/mark-read", json={"source_id": s2}).json() == {"updated": 1}
    assert unread() == [a1, a2]
    cutoff = hours_ago(24 * 5)
    assert api.post("/api/articles/mark-read", json={"older_than": cutoff}).json() == {"updated": 1}   # a2 seulement
    assert unread() == [a1]
    assert api.post("/api/articles/mark-read", json={"folder_id": folder}).json() == {"updated": 1}    # a1 (a2 déjà lu)
    assert unread() == []
    assert api.post("/api/articles/mark-read", json={"all": True}).json() == {"updated": 0}            # idempotent
    assert {a1, a2, a3} == set(ids(api.get("/api/articles")))                                           # rien de perdu


def test_mark_read_includes_hidden_duplicates_and_keeps_favorites(api, db):
    source = add_source(db, "A")
    cluster = add_cluster(db)
    old = add_article(db, source, "old", published=hours_ago(20), cluster_id=cluster)
    new = add_article(db, source, "new", published=hours_ago(2), cluster_id=cluster)
    api.patch(f"/api/articles/{old}/state", json={"is_favorite": True})
    assert api.post("/api/articles/mark-read", json={"all": True}).json() == {"updated": 2}
    assert api.get(f"/api/articles/{old}").json()["is_favorite"] is True
    assert api.get(f"/api/articles/{old}").json()["is_read"] is True and api.get(f"/api/articles/{new}").json()["is_read"]


def test_mark_read_accepts_dates_without_time_and_rejects_garbage(api, db):
    article = add_article(db, add_source(db, "A"), "1", published="2020-01-01T00:00:00Z")
    assert api.post("/api/articles/mark-read", json={"older_than": "2021-01-01"}).json() == {"updated": 1}
    assert api.post("/api/articles/mark-read", json={"older_than": "pas une date"}).status_code == 422
    assert article


# ------------------------------------------------------------------ compteurs


def test_counts_for_the_sidebar(api, db):
    folder = add_folder(db, "F")
    s1, s2, s3 = add_source(db, "S1", folder_id=folder), add_source(db, "S2", folder_id=folder), add_source(db, "S3")
    a1 = add_article(db, s1, "a1", published=hours_ago(1))
    add_article(db, s1, "a2", published=hours_ago(2))
    add_article(db, s2, "a3", published=hours_ago(3))
    shared = add_article(db, s1, "shared", published=hours_ago(4), extra_sources=(s2,))      # deux sources, même dossier
    add_article(db, s3, "a4", published=hours_ago(5))
    cluster = add_cluster(db)
    add_article(db, s3, "dup1", published=hours_ago(20), cluster_id=cluster)
    add_article(db, s3, "dup2", published=hours_ago(10), cluster_id=cluster)                  # un seul représentant compte
    counts = api.get("/api/counts").json()
    assert counts["total_unread"] == 6 and counts["favorites"] == 0       # 7 articles, dont 2 du même sujet
    assert counts["sources"] == {str(s1): 3, str(s2): 2, str(s3): 2}
    assert counts["folders"] == {str(folder): 4}                                            # « shared » compté une fois
    api.patch(f"/api/articles/{a1}/state", json={"is_read": True, "is_favorite": True})
    api.patch(f"/api/articles/{shared}/state", json={"is_read": True})
    counts = api.get("/api/counts").json()
    assert (counts["total_unread"], counts["favorites"]) == (4, 1)
    assert counts["sources"][str(s1)] == 1 and counts["folders"][str(folder)] == 2


def test_empty_database(api):
    assert api.get("/api/articles").json() == {"items": [], "next_cursor": None}
    assert api.get("/api/counts").json() == {"total_unread": 0, "favorites": 0, "sources": {}, "folders": {}}
