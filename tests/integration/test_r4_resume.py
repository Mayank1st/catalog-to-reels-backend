"""R4: kill -9 the real process in the middle of a batch, start it again: it carries on and remakes nothing."""
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys

import httpx
import pytest
import sql
from app.core.config import settings
from conftest import ROOT, fill, provider_calls, until

DONE_CLIPS = "SELECT id, clip_no, clip_path FROM shots WHERE clip_path IS NOT NULL"
MOMENTS = {
    "while the directors write": "SELECT 1 FROM ai_calls WHERE purpose = 'director'",
    "while a photo is being sent": "SELECT 1 FROM ai_calls WHERE purpose = 'video' AND state = 'reserved'",
    "while a video job is at the provider": "SELECT 1 FROM ai_calls WHERE purpose = 'video' AND state = 'submitted'",
    "after the first video clip": "SELECT 1 FROM ai_calls WHERE purpose = 'video' AND state = 'succeeded'",
}


@pytest.fixture
def server():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    running = []

    def boot():
        running.append(subprocess.Popen([sys.executable, str(ROOT / "tests" / "fast_server.py"), str(port)],
                                        env={**os.environ, "DATA_DIR": str(settings.data_dir), "FAKE_DELAY": "0.3"}))
        url = f"http://127.0.0.1:{port}"

        def up():
            assert running[-1].poll() is None, "the server stopped"
            try:
                return httpx.get(url + "/api/me").status_code == 401
            except httpx.TransportError:
                return False

        until(up)
        client = httpx.Client(base_url=url)
        client.post("/api/login", json={"username": "pinecrate", "password": "pinecrate-demo"}).raise_for_status()
        return running[-1], client

    yield boot
    running[-1].kill()


@pytest.mark.parametrize("moment", MOMENTS)
def test_killed_and_restarted(server, moment):
    fill(1)
    process, client = server()
    token = client.get("/api/run-token").json()["run_token"]
    batch_id = client.post("/api/batches", json={"run_token": token}).json()["batch_id"]
    until(lambda: sql.one(MOMENTS[moment]))
    process.send_signal(signal.SIGKILL)
    process.wait()

    digest = lambda path: hashlib.sha256(open(path, "rb").read()).hexdigest()
    kept = {(c["id"], c["clip_path"]): digest(c["clip_path"]) for c in sql.rows(DONE_CLIPS)}
    assert sql.one("SELECT state FROM batches")["state"] != "review"
    if moment.startswith("while a"):  # the other two granted shots wait their turn, and nothing is booked for them yet
        assert sql.one("SELECT SUM(units) FROM ai_calls WHERE purpose = 'video'")[0] == settings.clip_units
    lost_calls = sql.one("SELECT COUNT(*) FROM ai_calls WHERE state = 'reserved' AND provider = 'fake-groq'")[0]

    _, client = server()
    batch = until(lambda: (b := client.get(f"/api/batches/{batch_id}").json())["state"] == "review" and b)
    assert [r["state"] for r in batch["reels"]] == ["ready"] * 5
    assert len(provider_calls("video")) == 3  # the same three clips, never a fourth
    assert sum(s["decision"] == "video" for r in batch["reels"] for s in r["shots"]) == 3  # and none was given up
    assert len(provider_calls("text")) <= 22 + lost_calls  # only calls cut off by the kill were asked again
    for (_, path), before in kept.items():
        assert digest(path) == before
    if moment == "after the first video clip":
        assert kept
    print(json.dumps({"moment": moment, "clips kept": len(kept), "video calls": 3, "text calls cut off": lost_calls}))
