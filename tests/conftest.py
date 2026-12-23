"""Shared by all tests: a fresh database for each test, logged-in clients, and small helpers.

`a` and `b` are the two brands: a client logged in as Pinecrate (with products) and as Lowtide.
"""
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))


def ignore_env_file() -> None:
    """The environment wins over .env. So setting every name here means that no test can read live
    mode, a key or a limit from the user's .env file."""
    for line in (ROOT / ".env.example").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            name = line.split("=")[0]
            os.environ[name] = ""
    test_folder = tempfile.mkdtemp()
    os.environ["DATA_DIR"] = test_folder
    os.environ["DATABASE_URL"] = f"sqlite:///{test_folder}/db.sqlite"  # never the real database
    os.environ["AI_MODE"] = "fake"
    os.environ["FAKE_DELAY"] = "0"


ignore_env_file()  # must run before the app is imported, because the app reads its settings then

import fast_media  # noqa: E402
import pytest  # noqa: E402
import sql  # noqa: E402
from app.core import security  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.init import init_database  # noqa: E402
from app.integrations import fakes, mock_shop, photos  # noqa: E402
from app.integrations.base import Limits  # noqa: E402
from app.main import app  # noqa: E402
from app.media import cutout  # noqa: E402
from app.schemas.ai_call import CallRequest  # noqa: E402
from app.services import catalog, ledger  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

# Kept for the tests of these three; all other tests use the quick stand-ins
real = {"cut_out": cutout.cut_out, "card": cutout.card, "fetch": photos.fetch}
fast_media.install()


@pytest.fixture(autouse=True)
def fresh_app(tmp_path, monkeypatch):
    """Every test gets its own database, files and fakes, and waits for its background work to end."""
    threads_before = set(threading.enumerate())
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path}/db.sqlite")
    monkeypatch.setattr(security, "BCRYPT_ROUNDS", 4)  # the quickest that bcrypt allows
    monkeypatch.setattr(ledger, "BACKOFF", (0.01, 0.02))  # hardly any waiting

    fake_text = fakes.FakeText()
    fake_text.drift_once = False  # the fake critic passes every clip
    monkeypatch.setattr(fakes, "text", fake_text)
    monkeypatch.setattr(fakes, "video", fakes.FakeVideo())
    init_database()

    yield  # the test runs here

    new_threads = set(threading.enumerate()) - threads_before
    for thread in new_threads:
        thread.join(20)
        assert not thread.is_alive(), f"{thread.name} is still running"


@pytest.fixture
def a() -> TestClient:
    fill(1)
    return login("pinecrate")


@pytest.fixture
def b() -> TestClient:
    return login("lowtide")


# ---------- Helpers ----------

def login(name: str) -> TestClient:
    client = TestClient(app)
    reply = client.post("/api/login", json={"username": name, "password": f"{name}-demo"})
    assert reply.status_code == 200
    return client


def fill(brand_id: int) -> None:
    """Import the recorded mock.shop reply as this brand's catalog."""
    reply = json.loads((ROOT / "fixtures" / "mock_shop.json").read_text())
    products = mock_shop.parse(reply)

    def load_products():
        return products, []

    def is_imported():
        row = sql.one("SELECT state FROM imports WHERE brand_id = ?", brand_id)
        return row["state"] == "done"

    catalog.start_import(brand_id, "fixture", load_products)
    until(is_imported)


def until(check, seconds: float = 20):
    """Ask again and again until `check` gives something true, and return that."""
    end = time.time() + seconds
    while time.time() < end:
        value = check()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("timed out")


def start(client: TestClient) -> str:
    """Start a batch the way the button does. Returns its id."""
    token = client.get("/api/run-token").json()["run_token"]
    reply = client.post("/api/batches", json={"run_token": token})
    assert reply.status_code == 201, reply.text
    return reply.json()["batch_id"]


def finished(client: TestClient, batch_id: str) -> dict:
    """Wait for the batch to end and return it."""

    def get_if_finished():
        batch = client.get(f"/api/batches/{batch_id}").json()
        if batch["state"] in ("review", "failed"):
            return batch
        return None

    return until(get_if_finished)


def all_shots(batch: dict) -> list[dict]:
    shots = []
    for reel in batch["reels"]:
        shots += reel["shots"]
    return shots


def call_request(
    target: str,
    purpose: str = "x",
    units: float = 1,
    limits: Limits = Limits("units"),
    **options,
) -> CallRequest:
    """One AI call to a made-up provider, for the tests of the ledger."""
    return CallRequest(
        brand_id=1,
        batch_id=1,
        target=target,
        purpose=purpose,
        provider="p",
        model="m",
        units=units,
        limits=limits,
        **options,
    )


def provider_calls(kind: str | None = None) -> list[dict]:
    """What the fakes were really asked to do, from their own list and not from our database."""
    path = settings.data_dir / "fake_calls.jsonl"
    if not path.exists():
        return []
    calls = [json.loads(line) for line in path.read_text().splitlines()]
    if kind is None:
        return calls
    return [call for call in calls if call["kind"] == kind]
