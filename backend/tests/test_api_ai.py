"""API de l'IA et de DISCOVER (faux modèle, aucune connexion à Ollama)."""
import threading
import time

import pytest

from apihelp import add_article, add_source, hours_ago, open_db
from fake_llm import FakeProvider, default_responder, down
from feeds import ok, rss


@pytest.fixture
def db(api):
    connection = open_db(api)
    yield connection
    connection.close()


@pytest.fixture
def source(db):
    return add_source(db, "Quanta")


def finish(api, timeout=10):
    assert api.app_instance.state.collector.wait(timeout), "l'exécution ne s'est pas terminée"


def evaluate(api, **body):
    response = api.post("/api/runs/evaluate", json=body or None)
    assert response.status_code == 202, response.text
    finish(api)
    return api.get(f"/api/runs/{response.json()['run_id']}").json()


def seed(db, source):
    """Quatre articles récents : deux pertinents (dont un important), un banal, un quiz écarté par le préfiltre."""
    return {
        "major": add_article(db, source, "major", title="Accord majeur signé à Genève", published=hours_ago(1)),
        "quantum": add_article(db, source, "quantum", title="Résultat quantique remarquable", published=hours_ago(2)),
        "boring": add_article(db, source, "boring", title="Sujet banal du jour", published=hours_ago(3)),
        "quiz": add_article(db, source, "quiz", title="Quiz de la semaine", published=hours_ago(4)),
    }


# ================================================================== état


def test_status_reports_ollama_and_pending_work_even_before_any_evaluation(api, db, source):
    seed(db, source)
    status = api.get("/api/ai/status").json()
    assert status["ollama"] == {"reachable": True, "model": "fake:model", "model_installed": True, "error": None}
    assert (status["pending"], status["up_to_date"], status["rejected"], status["given_up"]) == (3, 0, 1, 0)   # le quiz est écarté
    settings = api.app_instance.state.settings
    assert (status["relevance_threshold"], status["importance_threshold"], status["freshness_days"]) == (
        settings["selection"]["relevance_min_for_discover"],
        settings["selection"]["importance_min_for_daily"],
        settings["prefilter"]["freshness_days"],
    )
    assert status["profile_version"] >= 1 and status["prompt_version"].startswith("evaluate_v0:")


def test_status_when_ollama_is_down_still_answers(api, db, source, llm):
    seed(db, source)
    llm.reachable = False
    body = api.get("/api/ai/status")
    assert body.status_code == 200
    assert body.json()["ollama"]["reachable"] is False and "injoignable" in body.json()["ollama"]["error"]
    assert body.json()["pending"] == 3
    llm.reachable, llm.installed = True, False
    assert "ollama pull fake:model" in api.get("/api/ai/status").json()["ollama"]["error"]


# ================================================================== évaluation en arrière-plan


def test_evaluation_run_is_incremental_and_reports_progress(api, db, source):
    seed(db, source)
    run = evaluate(api)
    assert (run["status"], run["articles_to_evaluate"], run["articles_evaluated"], run["articles_relevant"]) == ("succeeded", 3, 3, 2)
    assert (run["ollama_model"], run["feeds_total"], run["stage"], run["note"], run["error"]) == ("fake:model", 0, "done", None, None)
    status = api.get("/api/ai/status").json()
    assert (status["pending"], status["up_to_date"]) == (0, 3)
    again = evaluate(api)
    assert (again["articles_to_evaluate"], again["status"]) == (0, "succeeded")
    assert len(api.app_instance.state.llm_provider_factory().distinct_titles) == 3        # le modèle n'a jamais revu un article


def test_evaluation_can_be_limited(api, db, source):
    seed(db, source)
    assert evaluate(api, limit=1)["articles_to_evaluate"] == 1
    assert api.post("/api/runs/evaluate", json={"limit": 0}).status_code == 422
    assert api.post("/api/runs/evaluate", json={"limit": 1, "x": 1}).status_code == 422


def test_evaluation_refuses_to_start_when_the_model_is_unavailable(api, db, source, llm):
    seed(db, source)
    llm.reachable = False
    refused = api.post("/api/runs/evaluate")
    assert refused.status_code == 503 and "injoignable" in refused.json()["detail"]
    assert api.get("/api/runs/latest").status_code == 404                                   # aucune exécution créée
    llm.reachable, llm.installed = True, False
    assert "ollama pull" in api.post("/api/runs/evaluate").json()["detail"]


def test_a_second_run_is_refused_while_one_is_in_progress(api, db, source, llm):
    seed(db, source)
    gate = threading.Event()
    llm.responder = lambda title, index: (gate.wait(10), default_responder(title, index))[1]
    run_id = api.post("/api/runs/evaluate").json()["run_id"]
    try:
        conflict = api.post("/api/runs/evaluate")
        assert conflict.status_code == 409 and conflict.json()["detail"]["run_id"] == run_id
        assert api.post("/api/runs/collect").status_code == 409
    finally:
        gate.set()
    finish(api)


def test_cancellation_stops_after_the_current_article_and_resumes_later(api, db, source, llm):
    seed(db, source)
    gate = threading.Event()
    llm.responder = lambda title, index: (gate.wait(10), default_responder(title, index))[1]
    run_id = api.post("/api/runs/evaluate").json()["run_id"]
    deadline = time.time() + 5
    while not llm.titles and time.time() < deadline:
        time.sleep(0.01)
    assert api.post(f"/api/runs/{run_id}/cancel").status_code == 202
    gate.set()
    finish(api)
    run = api.get(f"/api/runs/{run_id}").json()
    assert (run["status"], run["articles_evaluated"], run["articles_to_evaluate"]) == ("cancelled", 1, 3)
    assert run["note"] == "1/3 articles évalués avant l'annulation" and run["finished_at"]
    assert api.get("/api/ai/status").json()["pending"] == 2                                  # la reprise continue où il s'est arrêté
    assert evaluate(api)["articles_to_evaluate"] == 2


def test_cancel_errors(api):
    assert api.post("/api/runs/999/cancel").status_code == 404
    run_id = api.post("/api/runs/collect").json()["run_id"]
    finish(api)
    assert api.post(f"/api/runs/{run_id}/cancel").status_code == 409                       # déjà terminée


def test_a_model_that_stops_answering_fails_the_run_without_looping_forever(api, db, source, llm):
    for index in range(8):
        add_article(db, source, f"a{index}", title=f"Article {index}", published=hours_ago(index + 1))
    llm.responder = down
    run = evaluate(api)
    assert run["status"] == "failed" and "ne répond plus" in run["error"]
    assert run["articles_evaluated"] == 3                                                  # coupe-circuit : 3 articles, pas 8


# ================================================================== collecte + évaluation


FEED = "https://a.org/feed"


def feed(n=3):
    return rss([{"title": f"Résultat quantique numéro {i}", "link": f"https://a.org/{i}", "pub": "Fri, 03 May 2024 10:00:00 GMT"}
                for i in range(n)])


def test_refresh_can_collect_then_evaluate_in_one_run(api, db, feed_routes):
    add_source(db, "A", FEED)
    feed_routes[FEED] = ok(rss([{"title": f"Résultat quantique numéro {i}", "link": f"https://a.org/{i}",
                                 "pub": time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(time.time() - 3600 * (i + 1)))} for i in range(3)]))
    run_id = api.post("/api/runs/collect", json={"evaluate": True}).json()["run_id"]
    finish(api)
    run = api.get(f"/api/runs/{run_id}").json()
    assert (run["status"], run["stage"], run["feeds_done"], run["articles_new"]) == ("succeeded", "done", 1, 3)
    assert (run["articles_to_evaluate"], run["articles_evaluated"], run["articles_relevant"], run["note"]) == (3, 3, 3, None)


def test_refresh_without_ollama_still_collects_and_says_so(api, db, feed_routes, llm):
    add_source(db, "A", FEED)
    feed_routes[FEED] = ok(rss([{"title": "Résultat quantique", "link": "https://a.org/1",
                                 "pub": time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(time.time() - 3600))}]))
    llm.reachable = False
    run_id = api.post("/api/runs/collect", json={"evaluate": True}).json()["run_id"]
    finish(api)
    run = api.get(f"/api/runs/{run_id}").json()
    assert (run["status"], run["articles_new"], run["articles_evaluated"]) == ("succeeded", 1, 0)          # collecte réussie
    assert run["note"].startswith("évaluation ignorée : Ollama injoignable") and run["error"] is None
    llm.reachable = True
    assert api.get("/api/ai/status").json()["pending"] == 1                                              # reste à évaluer
    assert evaluate(api)["articles_evaluated"] == 1


def test_collection_alone_never_touches_the_model(api, db, feed_routes, llm):
    add_source(db, "A", FEED)
    feed_routes[FEED] = ok(feed())
    api.post("/api/runs/collect")
    finish(api)
    assert llm.titles == []
    run = api.get("/api/runs/latest").json()
    assert (run["articles_to_evaluate"], run["ollama_model"], run["note"]) == (0, None, None)


def test_a_failed_collection_skips_the_evaluation(api, db, feed_routes, llm):
    add_source(db, "A", FEED)
    feed_routes[FEED] = ok(b"")
    run_id = api.post("/api/runs/collect", json={"evaluate": True}).json()["run_id"]
    finish(api)
    run = api.get(f"/api/runs/{run_id}").json()
    assert (run["status"], run["articles_evaluated"]) == ("failed", 0) and llm.titles == []


# ================================================================== détail, décisions manuelles


def test_article_detail_explains_the_decision(api, db, source):
    ids = seed(db, source)
    evaluate(api)
    detail = api.get(f"/api/articles/{ids['quantum']}").json()["evaluation"]
    assert (detail["relevant"], detail["daily"], detail["category_key"], detail["category_label"]) == (True, False, "quantum_physics", "Physique quantique")
    assert detail["daily_section"] == "physics_mathematics" and detail["override"] is None
    assert (detail["ai"]["relevance_score"], detail["ai"]["importance_score"], detail["ai"]["reason"], detail["ai"]["model"]) == (9, 4, "Raison simulée.", "fake:model")
    assert detail["prefilter_status"] == "passed"
    quiz = api.get(f"/api/articles/{ids['quiz']}").json()["evaluation"]
    assert (quiz["prefilter_status"], quiz["prefilter_reason"], quiz["ai"], quiz["relevant"]) == ("rejected", "titre contenant « quiz »", None, False)


def test_manual_override_beats_the_ai_and_is_reversible(api, db, source):
    ids = seed(db, source)
    evaluate(api)
    url = f"/api/articles/{ids['major']}/override"
    result = api.put(url, json={"relevant": False}).json()
    assert (result["relevant"], result["daily"]) == (False, False)                          # « pas pertinent » retire aussi de DAILY
    assert (result["ai"]["relevant"], result["ai"]["daily"]) == (True, True)               # le résultat de l'IA reste visible
    assert result["override"]["relevant"] is False and result["override"]["updated_at"]

    changed = api.put(url, json={"category_key": "economy"}).json()                        # un champ absent reste inchangé
    assert (changed["category_key"], changed["category_label"], changed["override"]["relevant"]) == ("economy", "Économie", False)
    assert api.put(url, json={"relevant": None}).json()["relevant"] is True               # retirer un champ : l'IA reprend la main
    assert api.get(f"/api/articles/{ids['major']}").json()["evaluation"]["category_key"] == "economy"

    back = api.delete(url).json()
    assert (back["relevant"], back["daily"], back["category_key"], back["override"]) == (True, True, "geopolitics_diplomacy", None)
    api.put(url, json={"category_key": "economy"})
    assert api.put(url, json={"category_key": None}).json()["override"] is None            # plus rien de défini : ligne supprimée
    assert db.execute("SELECT COUNT(*) FROM article_overrides").fetchone()[0] == 0


def test_override_validation(api, db, source):
    ids = seed(db, source)
    url = f"/api/articles/{ids['boring']}/override"
    assert api.put(url, json={}).status_code == 422
    assert api.put(url, json={"relevant": False, "daily": True}).status_code == 422
    assert api.put(url, json={"category_key": "inexistante"}).status_code == 422
    assert api.put(url, json={"relevant": True, "x": 1}).status_code == 422
    assert api.put(url, json={"daily": True}).json()["relevant"] is True                  # important => pertinent
    assert api.put(url, json={"relevant": False}).status_code == 422                       # contradictoire avec « important » déjà posé
    assert api.put("/api/articles/999/override", json={"relevant": True}).status_code == 404
    assert api.delete("/api/articles/999/override").status_code == 404
    stored = db.execute("SELECT relevant, daily FROM article_overrides").fetchone()
    assert (stored["relevant"], stored["daily"]) == (None, 1)                                              # la requête refusée n'a rien écrit


def test_reevaluation_forces_the_model_and_never_touches_manual_decisions(api, db, source, llm):
    ids = seed(db, source)
    evaluate(api)
    api.put(f"/api/articles/{ids['quantum']}/override", json={"relevant": False})
    calls = len(llm.titles)
    result = api.post(f"/api/articles/{ids['quantum']}/reevaluate")
    assert result.status_code == 200 and len(llm.titles) == calls + 1
    assert result.json()["relevant"] is False and result.json()["ai"]["relevant"] is True and result.json()["override"]["relevant"] is False
    history = db.execute("SELECT is_current FROM ai_evaluations WHERE article_id = ? ORDER BY id", (ids["quantum"],)).fetchall()
    assert [row[0] for row in history] == [0, 1]


def test_reevaluation_works_even_for_old_or_prefiltered_articles_and_reports_failures(api, db, source, llm):
    old = add_article(db, source, "old", title="Quiz très ancien quantique", published=hours_ago(24 * 30))
    assert api.post(f"/api/articles/{old}/reevaluate").json()["ai"]["relevance_score"] == 9          # forcé : ni fenêtre ni préfiltre
    llm.responder = lambda title, index: "pas du json"
    failed = api.post(f"/api/articles/{old}/reevaluate")
    assert failed.status_code == 502 and "a échoué" in failed.json()["detail"]
    llm.reachable = False
    assert api.post(f"/api/articles/{old}/reevaluate").status_code == 503
    assert api.post("/api/articles/999/reevaluate").status_code == 404


# ================================================================== DISCOVER


def discover(api, **params):
    response = api.get("/api/discover", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_discover_lists_only_relevant_articles_newest_first_with_the_reason(api, db, source):
    ids = seed(db, source)
    evaluate(api)
    page = discover(api)
    assert [item["id"] for item in page["items"]] == [ids["major"], ids["quantum"]]        # ni le banal, ni le quiz
    first = page["items"][0]
    assert (first["category_key"], first["category_label"], first["daily_section"]) == ("geopolitics_diplomacy", "Géopolitique et diplomatie", "world")
    assert (first["relevance_score"], first["importance_score"], first["reason"], first["has_override"]) == (9, 9, "Raison simulée.", False)
    assert first["selected_at"] and first["sources"][0]["name"] == "Quanta" and first["title"] == "Accord majeur signé à Genève"
    assert page["next_cursor"] is None


def test_discover_excludes_duplicates_and_follows_manual_decisions(api, db, source):
    ids = seed(db, source)
    evaluate(api)
    db.execute("INSERT INTO story_clusters DEFAULT VALUES")
    db.execute("UPDATE articles SET cluster_id = 1 WHERE id IN (?, ?)", (ids["quantum"], ids["boring"]))   # même sujet : « quantum » est le plus récent
    db.commit()
    assert ids["boring"] not in [i["id"] for i in discover(api)["items"]]
    api.put(f"/api/articles/{ids['major']}/override", json={"relevant": False})                          # retiré à la main
    api.put(f"/api/articles/{ids['quiz']}/override", json={"relevant": True, "category_key": "culture_curiosities"})  # ajouté à la main
    page = discover(api)
    assert {i["id"] for i in page["items"]} == {ids["quantum"], ids["quiz"]}                              # ni « major » (retiré), ni « boring » (doublon)
    added = next(item for item in page["items"] if item["id"] == ids["quiz"])
    assert (added["has_override"], added["category_label"], added["relevance_score"], added["selected_at"] is not None) == (True, "Culture et découvertes insolites", None, True)


def test_discover_filters(api, db, source):
    other = add_source(db, "Nature")
    ids = seed(db, source)
    ids["nat"] = add_article(db, other, "nat", title="Autre résultat quantique", published=hours_ago(30))
    evaluate(api)
    assert {i["id"] for i in discover(api, category="quantum_physics")["items"]} == {ids["quantum"], ids["nat"]}
    assert [i["id"] for i in discover(api, category="geopolitics_diplomacy")["items"]] == [ids["major"]]
    assert [i["id"] for i in discover(api, source_id=other)["items"]] == [ids["nat"]]
    assert ids["nat"] not in [i["id"] for i in discover(api, period="24h")["items"]]
    assert [i["id"] for i in discover(api, q="QUANTIQUE", period="24h")["items"]] == [ids["quantum"]]
    api.patch(f"/api/articles/{ids['major']}/state", json={"is_read": True, "is_favorite": True})
    assert ids["major"] not in [i["id"] for i in discover(api, unread=True)["items"]]
    assert [i["id"] for i in discover(api, favorites=True)["items"]] == [ids["major"]]
    api.put(f"/api/articles/{ids['nat']}/override", json={"category_key": None, "relevant": True})
    assert discover(api, category="none")["items"] == []
    for bad in ({"selected_on": "hier"}, {"limit": 0}, {"period": "1y"}, {"cursor": "xx"}):
        assert api.get("/api/discover", params=bad).status_code == 422


def test_discover_history_by_selection_day_and_pagination(api, db, source):
    ids = seed(db, source)
    evaluate(api)
    today = time.strftime("%Y-%m-%d", time.gmtime())
    assert discover(api, selected_on=today)["items"] and discover(api, selected_on="2020-01-01")["items"] == []
    assert api.get("/api/discover/days").json() == [{"day": today, "count": 2}]
    seen, cursor = [], None
    while True:
        page = discover(api, limit=1, **({"cursor": cursor} if cursor else {}))
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == [ids["major"], ids["quantum"]]
    assert api.get("/api/discover/days", params={"limit": 0}).status_code == 422


def test_discover_categories_counts(api, db, source):
    ids = seed(db, source)
    evaluate(api)
    api.put(f"/api/articles/{ids['boring']}/override", json={"relevant": True})                         # pertinent, sans catégorie IA ?
    counts = api.get("/api/discover/categories").json()
    by_key = {item["key"]: item for item in counts}
    assert by_key["geopolitics_diplomacy"]["count"] == 1 and by_key["quantum_physics"]["count"] == 1
    assert by_key["other"]["label"] == "Autre (hors centres d'intérêt)" and by_key["other"]["count"] == 1
    positions = [item["key"] for item in counts]
    assert positions.index("geopolitics_diplomacy") < positions.index("quantum_physics") < positions.index("other")   # ordre de categories.toml
    assert api.get("/api/discover/categories", params={"period": "24h", "unread": True}).status_code == 200


def test_feed_can_filter_by_category(api, db, source):
    ids = seed(db, source)
    evaluate(api)
    response = api.get("/api/articles", params={"category": "quantum_physics"})
    assert [item["id"] for item in response.json()["items"]] == [ids["quantum"]]
    assert api.get("/api/articles", params={"category": "inconnue"}).json()["items"] == []


def test_list_all_categories(api):
    categories = api.get("/api/categories").json()
    keys = [c["key"] for c in categories]
    assert "quantum_physics" in keys and "other" in keys
    assert keys.index("geopolitics_diplomacy") < keys.index("quantum_physics") < keys.index("other")


def test_thresholds_changed_in_settings_apply_at_startup_without_the_model(tmp_path, llm):
    from fastapi.testclient import TestClient

    from app.core.config import load_settings
    from app.db.connection import connect
    from app.db.migrate import migrate
    from app.main import create_app

    db_path = tmp_path / "t.db"
    connection = connect(db_path)
    migrate(connection)
    connection.execute("INSERT INTO sources (name, feed_url) VALUES ('S', 'https://s.org/f')")
    connection.execute("INSERT INTO articles (url_hash, canonical_url, title) VALUES ('h', 'https://x.org/1', 'Titre')")
    connection.execute("INSERT INTO ai_evaluations (article_id, model, prompt_version, status, relevance_score, importance_score, relevant, daily, is_current)"
                       " VALUES (1, 'm', 'p', 'ok', 9, 5, 1, 0, 1)")
    connection.commit()
    connection.close()
    settings = load_settings()
    settings["selection"] = {**settings["selection"], "relevance_min_for_discover": 10}                  # plus strict
    with TestClient(create_app(settings, db_path=db_path, llm_provider_factory=lambda: llm), base_url="http://127.0.0.1"):
        pass
    row = connect(db_path).execute("SELECT relevant, daily FROM ai_evaluations").fetchone()
    assert (row["relevant"], row["daily"]) == (0, 0)
    assert llm.titles == []
