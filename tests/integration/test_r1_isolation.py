"""Rule 1: two brands never see each other's catalog, reels or files. The brand comes from the login."""
import sql
from app.main import app
from conftest import fill, finished, start
from fastapi.testclient import TestClient

BODIES = {
    "/api/reels/{reel_id}/decision": {"decision": "approved"},
    "/api/shots/{shot_id}/redo": {"comment": "mine now"},
}


def test_every_route_hides_the_other_brand(a, b):
    batch = finished(a, start(a))
    reel = batch["reels"][0]
    shot = reel["shots"][0]
    ids_of_brand_a = {
        "batch_id": batch["id"],
        "reel_id": reel["id"],
        "shot_id": shot["id"],
        "product_id": reel["product"]["id"],
        "result_id": shot["critic_results"][0]["id"],
        "frame_number": 1,
    }

    # The list of routes comes from the app itself, so a new route cannot be forgotten
    tried = 0
    for path, methods in app.openapi()["paths"].items():
        if "{" not in path:
            continue
        url = path.format(**ids_of_brand_a)
        for method in methods:
            reply = b.request(method, url, json=BODIES.get(path))
            assert reply.status_code == 404, (method, url, reply.status_code)
            tried += 1
    assert tried == 8

    # Brand A still gets its own video, and nothing was changed
    assert a.get(reel["video_url"]).status_code == 200
    row = sql.one("SELECT state FROM reels WHERE id = ?", reel["id"])
    assert row["state"] == "ready"


def test_lists_are_empty_for_the_other_brand(a, b):
    finished(a, start(a))
    assert b.get("/api/catalog").json() == {"products": [], "import": None}
    assert b.get("/api/batches/latest").status_code == 404


def test_a_brand_in_the_request_is_ignored(a, b):
    reply = b.get("/api/catalog", params={"brand_id": 1}, headers={"X-Brand-Id": "1"})
    assert reply.json()["products"] == []

    fill(2)
    token = b.get("/api/run-token").json()["run_token"]
    reply = b.post("/api/batches", json={"run_token": token, "brand_id": 1})
    batch_id = reply.json()["batch_id"]
    row = sql.one("SELECT brand_id FROM batches WHERE id = ?", batch_id)
    assert row["brand_id"] == 2
    finished(b, batch_id)


def test_one_brands_start_form_does_not_work_for_the_other(a, b):
    fill(2)
    token_of_a = a.get("/api/run-token").json()["run_token"]
    reply = b.post("/api/batches", json={"run_token": token_of_a})
    assert reply.status_code == 422


def test_everything_except_login_needs_a_login():
    nobody = TestClient(app)
    any_ids = {
        "batch_id": 1,
        "reel_id": 1,
        "shot_id": 1,
        "product_id": 1,
        "result_id": 1,
        "frame_number": 1,
    }
    for path, methods in app.openapi()["paths"].items():
        if path in ("/api/login", "/api/logout"):
            continue
        for method in methods:
            reply = nobody.request(method, path.format(**any_ids))
            assert reply.status_code == 401, path

    wrong_login = {"username": "pinecrate", "password": "lowtide-demo"}
    assert nobody.post("/api/login", json=wrong_login).status_code == 401
