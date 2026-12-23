"""R1: two brands never see each other's catalog, reels or files, and the brand comes from the login."""
import re

import backend.main
from backend import db
from conftest import fill, finished, start
from fastapi.testclient import TestClient


def test_every_route_hides_the_other_brand(a, b):
    batch = finished(a, start(a))
    reel = batch["reels"][0]
    shot = reel["shots"][0]
    ids = {"batch_id": batch["id"], "reel_id": reel["id"], "shot_id": shot["id"], "product_id": reel["product"]["id"],
           "result_id": shot["critic_results"][0]["id"], "n": 1}
    bodies = {"/api/reels/{reel_id}/decision": {"decision": "approved"}, "/api/shots/{shot_id}/redo": {"comment": "mine now"}}
    tried = 0
    for path, methods in backend.main.app.openapi()["paths"].items():
        if "{" not in path:
            continue
        for method in methods:  # taken from the app itself, so a new route cannot be forgotten
            url = re.sub(r"{(\w+)}", lambda m: str(ids[m[1]]), path)
            r = b.request(method, url, json=bodies.get(path))
            assert r.status_code == 404, (method, url, r.status_code)
            tried += 1
    assert tried == 8
    assert a.get(reel["video_url"]).status_code == 200  # the owner still gets it
    assert db.one("SELECT state FROM reels WHERE id = ?", reel["id"])["state"] == "ready"


def test_lists_are_empty_for_the_other_brand(a, b):
    finished(a, start(a))
    assert b.get("/api/catalog").json() == {"products": [], "import": None}
    assert b.get("/api/batches/latest").status_code == 404


def test_a_brand_in_the_request_is_ignored(a, b):
    r = b.get("/api/catalog", params={"brand_id": 1}, headers={"X-Brand-Id": "1"})
    assert r.json()["products"] == []
    fill(2)
    token = b.get("/api/run-token").json()["run_token"]
    made = b.post("/api/batches", json={"run_token": token, "brand_id": 1}).json()["batch_id"]
    assert db.one("SELECT brand_id FROM batches WHERE id = ?", made)["brand_id"] == 2
    finished(b, made)


def test_one_brands_start_form_does_not_work_for_the_other(a, b):
    fill(2)
    token = a.get("/api/run-token").json()["run_token"]
    assert b.post("/api/batches", json={"run_token": token}).status_code == 422


def test_everything_except_login_needs_a_login():
    nobody = TestClient(backend.main.app)
    for path, methods in backend.main.app.openapi()["paths"].items():
        if path in ("/api/login", "/api/logout"):
            continue
        for method in methods:
            assert nobody.request(method, re.sub(r"{\w+}", "1", path)).status_code == 401, path
    assert nobody.post("/api/login", json={"username": "pinecrate", "password": "lowtide-demo"}).status_code == 401
