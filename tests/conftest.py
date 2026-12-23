import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
# The environment wins over .env, so naming every setting here means no test can read live mode, a key or a limit from it
os.environ.update({line.split("=")[0]: "" for line in (ROOT / ".env.example").read_text().splitlines() if "=" in line and line[0] != "#"})
os.environ.update(DATA_DIR=tempfile.mkdtemp(), AI_MODE="fake", FAKE_DELAY="0")

import fast_media  # noqa: E402
import pytest  # noqa: E402
import sql  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.init import init  # noqa: E402
from app.integrations import fakes, mock_shop, photos  # noqa: E402
from app.main import app  # noqa: E402
from app.media import cutout  # noqa: E402
from app.services import catalog, ledger  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

real = {"cut_out": cutout.cut_out, "card": cutout.card, "fetch": photos.fetch}  # for the tests of these three
fast_media.install()


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    """Every test gets its own database, files and providers, and waits for its own background work to end."""
    before = set(threading.enumerate())
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(ledger, "BACKOFF", (0.01, 0.02))
    text = fakes.FakeText()
    text.drift_once = False
    monkeypatch.setattr(fakes, "text", text)
    monkeypatch.setattr(fakes, "video", fakes.FakeVideo())
    init()
    yield
    for thread in set(threading.enumerate()) - before:
        thread.join(20)
        assert not thread.is_alive(), f"{thread.name} is still running"


def login(name: str) -> TestClient:
    client = TestClient(app)
    assert client.post("/api/login", json={"username": name, "password": f"{name}-demo"}).status_code == 200
    return client


def fill(brand: int) -> None:
    """Import the recorded mock.shop reply."""
    products = mock_shop.parse(json.loads((ROOT / "fixtures" / "mock_shop.json").read_text()))
    catalog.begin(brand, "fixture", lambda: (products, []))
    until(lambda: sql.one("SELECT state FROM imports WHERE brand_id = ?", brand)["state"] == "done")


def until(ready, seconds: float = 20):
    end = time.time() + seconds
    while time.time() < end:
        if value := ready():
            return value
        time.sleep(0.02)
    raise AssertionError("timed out")


def start(client) -> str:
    r = client.post("/api/batches", json={"run_token": client.get("/api/run-token").json()["run_token"]})
    assert r.status_code == 201, r.text
    return r.json()["batch_id"]


def finished(client, batch_id: str) -> dict:
    return until(lambda: (b := client.get(f"/api/batches/{batch_id}").json())["state"] in ("review", "failed") and b)


def provider_calls(kind: str | None = None) -> list[dict]:
    """What the fakes were really asked to do, written by the fakes themselves."""
    path = settings.data_dir / "fake_calls.jsonl"
    calls = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    return [c for c in calls if kind in (None, c["kind"])]


@pytest.fixture
def a():
    fill(1)
    return login("pinecrate")


@pytest.fixture
def b():
    return login("lowtide")
