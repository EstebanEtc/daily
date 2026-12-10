import threading

import pytest
from fastapi.testclient import TestClient

from apihelp import add_article, add_source, hours_ago, open_db
from app.core.config import load_settings
from app.main import create_app
from app.pipeline.manager import fail_interrupted_runs
from feeds import make_client, ok, rss

URL_A, URL_B = "https://a.org/feed", "https://b.org/feed"


def feed(prefix, n=3):
    return rss([{"title": f"{prefix} article numéro {i}", "link": f"https://{prefix}.org/{i}",
                 "pub": "Fri, 03 May 2024 10:00:00 GMT"} for i in range(n)])


@pytest.fixture
def db(api):
    connection = open_db(api)
    yield connection
    connection.close()


def finish(api, timeout=10):
    assert api.app_instance.state.collector.wait(timeout), "la collecte ne s'est pas terminée"


def test_collect_in_background_then_follow_the_run(api, db, feed_routes):
    add_source(db, "A", URL_A)
    feed_routes[URL_A] = ok(feed("a", 3))
    response = api.post("/api/runs/collect")
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    finish(api)

    run = api.get(f"/api/runs/{run_id}").json()
    assert (run["status"], run["feeds_total"], run["feeds_done"], run["feeds_failed"], run["articles_new"]) == (
        "succeeded", 1, 1, 0, 3)
    assert run["finished_at"] and run["error"] is None
    assert run["sources"][0]["name"] == "A" and run["sources"][0]["status"] == "ok" and run["sources"][0]["new_articles"] == 3
    assert api.get("/api/runs/latest").json()["id"] == run_id
    assert len(api.get("/api/articles").json()["items"]) == 3
    assert api.get("/api/health").json() == {"status": "ok", "schema_version": 3, "collecting": False}


def test_a_second_collection_is_refused_while_one_is_running(api, db, feed_routes):
    add_source(db, "A", URL_A)
    gate = threading.Event()

    def slow(request):
        gate.wait(10)
        return ok(feed("a"))

    feed_routes[URL_A] = slow
    run_id = api.post("/api/runs/collect").json()["run_id"]
    try:
        assert api.get("/api/health").json()["collecting"] is True
        assert api.get(f"/api/runs/{run_id}").json()["status"] == "running"
        conflict = api.post("/api/runs/collect")
        assert conflict.status_code == 409
        assert conflict.json()["detail"] == {"message": "une collecte est déjà en cours", "run_id": run_id}
    finally:
        gate.set()
    finish(api)
    again = api.post("/api/runs/collect")                    # terminée : on peut relancer
    assert again.status_code == 202 and again.json()["run_id"] == run_id + 1
    finish(api)
    second = api.get(f"/api/runs/{run_id + 1}").json()
    assert second["status"] == "succeeded" and second["articles_new"] == 0       # rien de nouveau : incrémental


def test_collection_can_be_limited_to_some_sources(api, db, feed_routes):
    a, b = add_source(db, "A", URL_A), add_source(db, "B", URL_B)
    feed_routes[URL_A], feed_routes[URL_B] = ok(feed("a")), ok(feed("b"))
    run_id = api.post("/api/runs/collect", json={"source_ids": [b]}).json()["run_id"]
    finish(api)
    run = api.get(f"/api/runs/{run_id}").json()
    assert run["feeds_total"] == 1 and [s["name"] for s in run["sources"]] == ["B"]
    assert {a_["sources"][0]["name"] for a_ in api.get("/api/articles").json()["items"]} == {"B"}
    assert a


def test_empty_selection_and_inactive_sources_collect_nothing(api, db, feed_routes):
    add_source(db, "A", URL_A, is_active=0)
    add_source(db, "B", URL_B, archived_at=hours_ago(1))
    feed_routes[URL_A], feed_routes[URL_B] = ok(feed("a")), ok(feed("b"))
    run_id = api.post("/api/runs/collect").json()["run_id"]
    finish(api)
    run = api.get(f"/api/runs/{run_id}").json()
    assert (run["status"], run["feeds_total"], run["sources"]) == ("succeeded", 0, [])
    run_id = api.post("/api/runs/collect", json={"source_ids": []}).json()["run_id"]
    finish(api)
    assert api.get(f"/api/runs/{run_id}").json()["feeds_total"] == 0


def test_failures_are_reported_per_source(api, db, feed_routes):
    add_source(db, "A", URL_A)
    add_source(db, "B", URL_B)
    feed_routes[URL_A], feed_routes[URL_B] = ok(feed("a")), ok(b"")                     # B : corps vide
    run_id = api.post("/api/runs/collect").json()["run_id"]
    finish(api)
    run = api.get(f"/api/runs/{run_id}").json()
    assert (run["status"], run["feeds_failed"], run["articles_new"]) == ("succeeded", 1, 3)
    by_name = {s["name"]: s for s in run["sources"]}
    assert by_name["B"]["status"] == "error" and by_name["B"]["error"]
    sources = {s["name"]: s for s in api.get("/api/sources").json()}
    assert (sources["A"]["last_status"], sources["B"]["last_status"], sources["B"]["consecutive_failures"]) == ("ok", "error", 1)


def test_unexpected_crash_marks_the_run_failed_and_unblocks_the_next_one(api, db, feed_routes):
    add_source(db, "A", URL_A)
    feed_routes[URL_A] = RuntimeError("bug imprévu")
    run_id = api.post("/api/runs/collect").json()["run_id"]
    finish(api)
    run = api.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "failed" and "RuntimeError" in run["error"] and run["finished_at"]
    feed_routes[URL_A] = ok(feed("a"))
    assert api.post("/api/runs/collect").status_code == 202                              # pas bloqué à jamais
    finish(api)


def test_no_run_yet_and_unknown_run(api):
    assert api.get("/api/runs/latest").status_code == 404
    assert api.get("/api/runs/999").status_code == 404
    assert api.post("/api/runs/collect", json={"source_ids": "tous"}).status_code == 422
    assert api.post("/api/runs/collect", json={"inconnu": 1}).status_code == 422


def test_runs_left_running_by_a_previous_session_are_closed_at_startup(api, db, tmp_path):
    stale = db.execute("INSERT INTO pipeline_runs (status) VALUES ('running')").lastrowid
    done = db.execute("INSERT INTO pipeline_runs (status, finished_at) VALUES ('succeeded', '2026-01-01T00:00:00Z')").lastrowid
    db.commit()
    assert fail_interrupted_runs(api.app_instance.state.db_path) == 1
    assert fail_interrupted_runs(api.app_instance.state.db_path) == 0                      # idempotent
    assert api.get(f"/api/runs/{stale}").json()["status"] == "failed"
    assert "interrompu" in api.get(f"/api/runs/{stale}").json()["error"]
    assert api.get(f"/api/runs/{done}").json()["status"] == "succeeded"

    db.execute("INSERT INTO pipeline_runs (status) VALUES ('running')")
    db.commit()
    with TestClient(create_app(load_settings(), db_path=api.app_instance.state.db_path), base_url="http://127.0.0.1") as fresh:
        assert fresh.get("/api/runs/latest").json()["status"] == "failed"                  # nettoyé au démarrage


# ------------------------------------------------------------------ sécurité locale


def test_requests_for_other_host_names_are_refused(api):
    assert api.get("/api/health", headers={"host": "evil.example.com"}).status_code == 400
    assert api.get("/api/health", headers={"host": "localhost:8000"}).status_code == 200


def test_cross_site_requests_cannot_write(api):
    """Un site web quelconque ne doit pas pouvoir créer ou modifier des données via le navigateur de l'utilisateur."""
    forged = api.post("/api/folders", content='{"name": "piraté"}', headers={"content-type": "text/plain", "origin": "https://evil.example"})
    assert forged.status_code == 403                                                     # origine tierce refusée
    forged_json = api.post("/api/daily/generate", headers={"origin": "https://evil.example"})
    assert forged_json.status_code == 403
    assert api.post("/api/daily/generate", headers={"origin": "null"}).status_code == 403
    assert api.post("/api/daily/generate", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert api.get("/api/folders").json() == []
    preflight = api.options("/api/folders", headers={"origin": "https://evil.example", "access-control-request-method": "POST"})
    assert "access-control-allow-origin" not in preflight.headers                        # aucun CORS : le navigateur bloque
