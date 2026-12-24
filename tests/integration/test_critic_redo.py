"""P6 and M5: one redo when the critic objects, then a person. Earlier verdicts are kept."""
import pytest
from app.integrations import fakes
from app.integrations.base import Limits
from conftest import finished, provider_calls, start


def critic_says(monkeypatch, *answers):
    """Scripted verdicts for the first pick's hero shot. Everything else passes."""
    ask, left = fakes.text.ask, list(answers)
    good = {"items_in_photo": 1, "items_in_frames": [1] * 5, "verdict": "same", "shape_ok": True, "colour_ok": True, "logo_text_ok": True, "added_objects": [], "issue": None}

    def scripted(purpose, rules, facts, images, schema, room):
        reply = ask(purpose, rules, facts, images, schema, room)
        if purpose == "critic" and facts["product"] == "Gray Leather Sneakers" and facts["clip_kind"] == "video" and left:
            return {**good, **left.pop(0)}, None
        return reply

    monkeypatch.setattr(fakes.text, "ask", scripted)


CHANGED = {"verdict": "changed", "added_objects": ["hand"]}


def reel_list(client):
    return client.get("/api/batches/latest").json()["reels"]


def hero(batch):
    return batch["reels"][0], batch["reels"][0]["shots"][1]


def test_changed_then_fixed(a, monkeypatch):
    critic_says(monkeypatch, CHANGED)
    reel, shot = hero(finished(a, start(a)))
    assert (reel["state"], shot["state"]) == ("ready", "done")
    assert [c["verdict"] for c in shot["critic_results"]] == ["changed", "same"]
    assert all(a.get(u).status_code == 200 for c in shot["critic_results"] for u in c["frame_urls"])
    assert len(provider_calls("video")) == 4


def test_changed_twice_needs_a_person(a, monkeypatch):
    critic_says(monkeypatch, CHANGED, CHANGED)
    reel, shot = hero(finished(a, start(a)))
    assert (reel["state"], shot["state"]) == ("needs_person", "needs_person")
    assert reel["video_url"] and len(shot["critic_results"]) == 2 and len(provider_calls("video")) == 4


@pytest.mark.parametrize("answer", [{"verdict": "unsure"}, {"verdict": "same", "colour_ok": False}, {"verdict": "same", "added_objects": ["cup"]}])
def test_anything_short_of_a_clean_pass_is_not_a_pass(a, monkeypatch, answer):
    critic_says(monkeypatch, answer, answer)
    assert hero(finished(a, start(a)))[1]["state"] == "needs_person"


def test_redo_uses_cheap_motion_when_no_clip_is_left(a, monkeypatch):
    monkeypatch.setattr(fakes.video, "limits", Limits("GPU-seconds", 135))
    critic_says(monkeypatch, CHANGED)
    reel, shot = hero(finished(a, start(a)))
    assert (reel["state"], shot["decision"]) == ("ready", "cheap") and "Using cheap motion" in shot["decision_reason"]
    assert [r["shots"][1]["decision"] for r in reel_list(a)[1:3]] == ["video", "video"]  # the redo did not take their clips
