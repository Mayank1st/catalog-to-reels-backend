"""P1: both importers, and what a CSV must not be able to do."""
import pytest
from app.services import csv_import
from conftest import ROOT, until

HEAD = ",".join(csv_import.COLUMNS) + "\n"
GOOD = "1,Mug,A mug,12,cad,home,https://example.com/a.jpg,2026-01-02\n"


def imported(client):
    return until(lambda: (c := client.get("/api/catalog").json())["import"]["state"] != "running" and c)


def test_mock_shop_gives_29_products(a):
    products = a.get("/api/catalog").json()["products"]
    assert len(products) == 29 and sum(not p["available_for_sale"] for p in products) == 3
    assert a.get(products[0]["photo_url"]).headers["content-type"] == "image/jpeg"


def test_sample_csv(b):
    data = (ROOT / "sample_data" / "brand_b.csv").read_bytes()
    assert b.post("/api/catalog/import/csv", files={"file": ("brand_b.csv", data)}).status_code == 202
    done = imported(b)
    assert done["import"]["state"] == "done" and len(done["products"]) == 9


def test_bad_rows_reject_the_file_and_keep_the_old_catalog(a):
    bad = HEAD + GOOD + "2,Cup,,,CAD,,https://example.com/b.jpg,2026-01-02\n3,Jar,,5,CAD,,http://example.com/c.jpg,2026-01-02\n"
    assert a.post("/api/catalog/import/csv", files={"file": ("x.csv", bad.encode())}).status_code == 202
    after = imported(a)
    assert after["import"]["errors"] == [{"row": 3, "message": "price is missing"}, {"row": 4, "message": "image_url must start with https://"}]
    assert len(after["products"]) == 29


@pytest.mark.parametrize("data", [b"", b"a,b\n1,2\n", HEAD.encode(), b"\xff\xfe\x00"])
def test_unusable_files_are_refused(b, data):
    assert b.post("/api/catalog/import/csv", files={"file": ("x.csv", data)}).status_code == 422


def test_too_few_products_cannot_start(b):
    b.post("/api/catalog/import/csv", files={"file": ("x.csv", (HEAD + GOOD).encode())})
    imported(b)
    token = b.get("/api/run-token").json()["run_token"]
    assert b.post("/api/batches", json={"run_token": token}).status_code == 422
