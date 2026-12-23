"""Rule 4: kill the real process in the middle of a batch and start it again.
It carries on, and makes nothing twice."""
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
import sql
from app.core.config import settings
from conftest import ROOT, all_shots, fill, provider_calls, until

# When to kill the app: as soon as the query finds a row
MOMENTS = {
    "while the directors write":
        "SELECT 1 FROM ai_calls WHERE purpose = 'director'",
    "while a photo is being sent":
        "SELECT 1 FROM ai_calls WHERE purpose = 'video' AND state = 'reserved'",
    "while a video job is at the provider":
        "SELECT 1 FROM ai_calls WHERE purpose = 'video' AND state = 'submitted'",
    "after the first video clip":
        "SELECT 1 FROM ai_calls WHERE purpose = 'video' AND state = 'succeeded'",
}


class Server:
    """The real app in its own process, so that it can really be killed."""

    def __init__(self):
        with socket.socket() as free_socket:
            free_socket.bind(("127.0.0.1", 0))  # 0 means: any free port
            self.port = free_socket.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.process = None

    def start(self) -> httpx.Client:
        """Start the app and log in."""
        command = [sys.executable, str(ROOT / "tests" / "fast_server.py"), str(self.port)]
        environment = {
            **os.environ,
            "DATA_DIR": str(settings.data_dir),
            "DATABASE_URL": settings.database_url,
            "FAKE_DELAY": "0.3",  # slow enough to kill it in the middle of something
        }
        self.process = subprocess.Popen(command, env=environment)
        until(self.is_up)

        client = httpx.Client(base_url=self.url)
        login = {"username": "pinecrate", "password": "pinecrate-demo"}
        client.post("/api/login", json=login).raise_for_status()
        return client

    def is_up(self) -> bool:
        assert self.process.poll() is None, "the server stopped"
        try:
            return httpx.get(f"{self.url}/api/me").status_code == 401
        except httpx.TransportError:
            return False

    def kill(self) -> None:
        self.process.send_signal(signal.SIGKILL)  # like `kill -9`: no time to clean up
        self.process.wait()


@pytest.fixture
def server():
    server = Server()
    yield server
    server.kill()


def get_hash(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.mark.parametrize("moment", MOMENTS)
def test_killed_and_restarted(server, moment):
    fill(1)
    client = server.start()
    token = client.get("/api/run-token").json()["run_token"]
    batch_id = client.post("/api/batches", json={"run_token": token}).json()["batch_id"]

    def moment_has_come():
        return sql.one(MOMENTS[moment])

    until(moment_has_come)
    server.kill()

    # What was finished when the app died
    assert sql.one("SELECT state FROM batches")["state"] != "review"
    hash_by_clip = {}
    for row in sql.rows("SELECT clip_path FROM shots WHERE clip_path IS NOT NULL"):
        hash_by_clip[row["clip_path"]] = get_hash(row["clip_path"])
    lost_calls = sql.one(
        "SELECT COUNT(*) FROM ai_calls WHERE state = 'reserved' AND provider = 'fake-groq'"
    )[0]
    if moment.startswith("while a"):
        # Only the clip being made is booked. The other two shots still wait for their turn
        booked = sql.one("SELECT SUM(units) FROM ai_calls WHERE purpose = 'video'")[0]
        assert booked == settings.clip_units

    client = server.start()

    def get_finished_batch():
        batch = client.get(f"/api/batches/{batch_id}").json()
        if batch["state"] == "review":
            return batch
        return None

    batch = until(get_finished_batch)
    for reel in batch["reels"]:
        assert reel["state"] == "ready"

    # The same three clips: never a fourth, and none was given up
    assert len(provider_calls("video")) == 3
    video_shots = [shot for shot in all_shots(batch) if shot["decision"] == "video"]
    assert len(video_shots) == 3
    # Only the calls that the kill cut off were asked again. A batch needs 22
    assert len(provider_calls("text")) <= 22 + lost_calls
    # The clips from before the kill are the same files
    for clip_path, old_hash in hash_by_clip.items():
        assert get_hash(clip_path) == old_hash
    if moment == "after the first video clip":
        assert hash_by_clip

    summary = {
        "moment": moment,
        "clips kept": len(hash_by_clip),
        "video calls": 3,
        "text calls cut off": lost_calls,
    }
    print(json.dumps(summary))
