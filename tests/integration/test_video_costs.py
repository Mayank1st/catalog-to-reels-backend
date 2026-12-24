"""What a bad day at the video provider may cost. The event streams were recorded from a local Gradio 6.1.0, the Space's version."""
import json

import httpx
import pytest
import sql
from app.core.config import settings
from app.core.exceptions import CallFailed
from app.integrations import fakes, video
from app.services import ledger
from conftest import call_request, finished, provider_calls, start


def stream(success, output):
    return ['data: {"msg": "estimation", "rank": 0}', "", 'data: {"msg": "process_starts"}', "",
            "data: " + json.dumps({"msg": "process_completed", "success": success, "output": output}), "", 'data: {"msg": "close_stream"}']


QUOTA = stream(False, {"error": "You have exceeded your free ZeroGPU quota (45s requested vs. 12s left). Try again in 5:12:09", "duration": 10,
                       "visible": True, "title": "ZeroGPU quota exceeded"})
NO_GPU = stream(False, {"error": "No GPU was available after 60s. Retry later", "duration": 10, "visible": True, "title": "ZeroGPU queue timeout"})
CRASH = stream(False, {"error": None})
GONE = ['data: {"msg": "unexpected_error", "message": "404: Not Found", "session_not_found": true, "success": false}']
OK = stream(True, {"data": [{"path": "/tmp/clip.mp4", "url": "x"}, 7]})


class Space:
    """The real adapter, talking to a scripted Space instead of the network."""

    def __init__(self, monkeypatch, listen=OK, upload=None, join=None):
        self.asked, self.scripts = [], {"upload": upload, "join": join}
        self.listen = listen
        monkeypatch.setattr(settings, "hf_token", "test")
        monkeypatch.setattr(video.Wan, "QUIET", 0)
        monkeypatch.setattr(video.Wan, "transport", httpx.MockTransport(self.answer))

    def answer(self, request):
        step = request.url.path.split("/")[-1]
        self.asked.append(step)
        if step == "join":
            self.prompt = json.loads(request.content)["data"][1]
        if error := self.scripts.get(step):
            raise error
        return httpx.Response(200, **{"upload": {"json": ["/tmp/still.jpg"]}, "join": {"json": {"event_id": "e"}},
                                      "config": {"json": {"dependencies": [{"id": 4, "api_name": "generate_video"}]}},
                                      "data": {"text": "\n".join(self.listen)}}.get(step, {"content": b"clip"}))

    def make(self, tmp_path):
        """One clip through the ledger, as the worker does it. Returns (error or None, units kept)."""
        still, wan, error = tmp_path / "still.jpg", video.Wan(), None
        still.write_bytes(b"photo")
        try:
            ledger.call_with_budget(call_request("shot:1", "video", 45, wan.limits, scarce=True),
                                    lambda job: (wan.generate(still, "push in", 7, tmp_path / "out.mp4", job) or {}, None))
        except CallFailed as e:
            error = str(e)
        return error, sql.one("SELECT SUM(units) FROM ai_calls")[0]


def test_a_clip_is_made_and_costs_one(monkeypatch, tmp_path):
    space = Space(monkeypatch)
    assert space.make(tmp_path) == (None, 45) and (tmp_path / "out.mp4").read_bytes() == b"clip"
    assert space.asked == ["upload", "config", "join", "data", "clip.mp4"]
    assert space.prompt == f"push in {video.CAMERA_RULE}"  # without it the model invents parts of the product


@pytest.mark.parametrize("listen, words, sent, units", [
    (QUOTA, "exceeded your free ZeroGPU quota", 1, 0),  # M1: final, and nobody used a GPU
    (NO_GPU, "No GPU was available", 3, 0),  # M1: free, so worth trying again
    (CRASH, "no reason given", 1, 45),  # the GPU may have run
    (GONE, "no longer has this job", 1, 45),
])
def test_what_the_space_says_decides_the_cost(monkeypatch, tmp_path, listen, words, sent, units):
    space = Space(monkeypatch, listen)
    error, kept = space.make(tmp_path)
    assert words in error and (space.asked.count("join"), kept) == (sent, units)


@pytest.mark.parametrize("trouble, units", [
    ({"upload": httpx.ConnectError("down")}, 0),  # M3: nothing was sent
    ({"upload": httpx.ReadTimeout("slow")}, 0),
    ({"join": httpx.ConnectTimeout("down")}, 0),
    ({"join": httpx.ReadTimeout("slow")}, 45),  # it may have arrived, so it counts as spent
])
def test_only_a_request_that_may_have_arrived_costs(monkeypatch, tmp_path, trouble, units):
    space = Space(monkeypatch, **trouble)
    error, kept = space.make(tmp_path)
    assert error and kept == units
    assert len(space.asked) >= (3 if units == 0 else 1)  # free failures are tried again


def test_the_job_is_saved_before_it_is_sent(monkeypatch, tmp_path):
    space = Space(monkeypatch)
    answer, seen = space.answer, []

    def look(request):
        if request.url.path.endswith("join"):
            seen.append((sql.one("SELECT provider_job_id FROM ai_calls")[0], json.loads(request.content)["session_hash"]))
        return answer(request)

    monkeypatch.setattr(video.Wan, "transport", httpx.MockTransport(look))
    space.make(tmp_path)
    assert seen[0][0] and seen[0][0] == seen[0][1]


def test_a_stream_that_never_answers_is_given_up(monkeypatch, tmp_path):
    monkeypatch.setattr(video.Wan, "PATIENCE", -1)
    error, kept = Space(monkeypatch, ['data: {"msg": "heartbeat"}'] * 3).make(tmp_path)
    assert "no result after" in error and kept == 45


def test_a_failed_shot_cannot_take_another_shots_clip(a):
    """m1: the first clip sent is spent and useless. Its shot goes cheap; the other two still get theirs."""
    fakes.video.answers = [CRASH]
    batch = finished(a, start(a))
    heroes = [s for r in batch["reels"][:3] for s in r["shots"] if s["role"] == "hero"]
    assert sorted(s["decision"] for s in heroes) == ["cheap", "video", "video"] and len(provider_calls("video")) == 3
    lost = next(s for s in heroes if s["decision"] == "cheap")
    assert "no reason given" in lost["decision_reason"]  # the shot that failed, not one that found its clip gone


def test_a_free_refusal_is_tried_again_and_every_shot_gets_its_clip(a):
    fakes.video.answers = [NO_GPU, NO_GPU]
    batch = finished(a, start(a))
    assert [r["shots"][1]["decision"] for r in batch["reels"][:3]] == ["video"] * 3
    assert sql.one("SELECT SUM(units) FROM ai_calls WHERE purpose = 'video'")[0] == 135


def test_a_used_up_quota_costs_nothing_and_says_why(a):
    fakes.video.answers = [QUOTA] * 3
    batch = finished(a, start(a))
    assert all("ZeroGPU quota" in r["shots"][1]["decision_reason"] for r in batch["reels"][:3])
    assert a.get("/api/quota").json()["providers"][0]["left"] == settings.video_units_per_day
