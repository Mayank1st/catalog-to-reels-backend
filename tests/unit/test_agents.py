"""P2 to P4: what the agents may answer, and how they talk to the real service."""
import json

import httpx
import pytest
import sql
from app.agents import base, critic, director, planner
from app.agents.schemas import Decisions, Picks, ReelPlan, ShotPlan, Verdict
from app.core.config import settings
from app.core.exceptions import BadResponse, CallFailed, NotRun
from app.integrations import llm
from app.models import Batch
from app.workers.ledger_caller import make_caller
from PIL import Image

BOOT = {"title": "Boot", "price": "180.00", "currency": "CAD"}


def shot(**over):
    return ShotPlan(**{"role": "hook", "on_screen_text": "Look", "voice_over": "Look at how this one is made.", "motion_prompt": "x",
                              "cheap_motion": "pan", "seconds": 3.5, **over})


@pytest.mark.parametrize("words", ["Yours today for only $180 at last", "It is 180 dollars at the store today", "This boot is now CAD 180.00", "There is no price in this line"])
def test_true_prices_pass(words):
    director.check_shot(shot(voice_over=words), BOOT)


@pytest.mark.parametrize("over", [{"voice_over": "This pair is now yours for $90"}, {"on_screen_text": "CAD 90"}, {"voice_over": "It is one hundred eighty dollars today"},
                                  {"voice_over": "Too short"}, {"voice_over": "word " * 13},
                                  {"on_screen_text": "one two three four five six seven"}])
def test_wrong_prices_and_long_text_fail(over):
    with pytest.raises(BadResponse):
        director.check_shot(shot(**over), BOOT)


@pytest.mark.parametrize("said", ["Boot. $180.", "Boot. 180 dollars.", "Boot. CAD 180.00.", "Boot. 180 Canadian dollars.", "Boot. CAD 180."])
def test_a_price_is_always_written_the_same_way(said):
    assert director.tidy_shot(shot(role="cta", voice_over=said), BOOT).voice_over == "Boot. CAD 180."


def test_schemas_follow_the_strict_rules():
    def objects(node):
        if isinstance(node, (dict, list)):
            for v in node.values() if isinstance(node, dict) else node:
                yield from objects(v)
        if isinstance(node, dict) and node.get("type") == "object":
            yield node

    for model in (Picks, ReelPlan, ShotPlan, Decisions, Verdict):
        schema = base.strict_schema(model)
        assert all(o["additionalProperties"] is False and set(o["required"]) == set(o["properties"]) for o in objects(schema))
        assert not any(word in str(schema) for word in ("minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems"))


def test_live_mode_without_keys_fails_loudly():
    with pytest.raises(NotRun, match="GROQ_API_KEY"):
        llm.Text(True).ask("planner", "", {}, [], {}, 100)


SAME = {"items_in_photo": 1, "items_in_frames": [1] * 5, "verdict": "same", "shape_ok": True, "colour_ok": True, "logo_text_ok": True, "added_objects": [], "issue": None}


@pytest.fixture
def groq(monkeypatch, tmp_path):
    """The real adapter with a stand-in for the network. `answers` holds the next replies; the requests sent are returned."""
    sent, answers = [], []

    def reply(request):
        sent.append(json.loads(request.content))
        status, body = answers.pop(0)
        return httpx.Response(status, json=body)

    monkeypatch.setattr(settings, "groq_api_key", "test")
    monkeypatch.setattr(llm.Text, "transport", httpx.MockTransport(reply))
    monkeypatch.setattr(settings, "vision_tokens_per_minute", None)  # no waiting
    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (1400, 1400)).save(photo)
    return sent, answers, lambda n=0: critic.check_clip("live", make_caller(Batch(id=1, brand_id=1, run=1), f"shot:{n}"), "Boot", "video", "hero", photo, [photo] * 5)


def said(answer, reason="stop", tokens=2900):
    return 200, {"choices": [{"finish_reason": reason, "message": {"content": json.dumps(answer)}}], "usage": {"total_tokens": tokens}}


def test_the_critic_sends_two_pictures_and_keeps_the_estimate_booked(groq):
    sent, answers, criticise = groq
    answers.append(said(SAME))
    assert criticise().passed
    assert [p["type"] for p in sent[0]["messages"][0]["content"]] == ["text", "image_url", "image_url"]
    assert sent[0]["model"] == settings.vision_model and sent[0]["response_format"]["json_schema"]["strict"]
    row = sql.one("SELECT * FROM ai_calls")
    # Groq says 2,900 but takes more from the limit, so the higher estimate stays booked
    assert (row["provider"], row["unit"], row["tokens"]) == ("groq", "tokens", 2900) and row["units"] > 4000


@pytest.mark.parametrize("kind, role, passes", [("video", "hero", False), ("video", "cta", False), ("video", "hook", True), ("cheap", "hero", True)])
def test_a_missing_item_fails_even_if_the_model_says_same(monkeypatch, tmp_path, kind, role, passes):
    """Seen live on 2026-12-24: the critic counted one shoe in frame 5, and still answered "same"."""
    answer = Verdict(**{**SAME, "items_in_photo": 2, "items_in_frames": [2, 2, 2, 2, 1]})
    monkeypatch.setattr(critic, "ask", lambda mode, call, question: answer)
    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (90, 160)).save(photo)
    verdict = critic.check_clip("live", None, "Canvas Sneakers", kind, role, photo, [photo] * 5)
    assert verdict.passed is passes
    assert (verdict.verdict, verdict.issue) == (("same", None) if passes else ("changed", "Frame 5 shows 1 item(s), the photo shows 2."))


def test_a_picture_is_booked_by_its_size(groq):
    photo = settings.data_dir / "photo.jpg"
    text = llm.Text(True)
    tokens = lambda *pictures: text.size("", {}, pictures, {}) - text.size("", {}, [], {})
    assert (tokens(photo), tokens(photo, photo)) == (872, 3102)  # 768x768 for the director, 1024x1024 each for the critic


def test_bad_answers_are_tried_again_and_never_pass(groq):
    sent, answers, criticise = groq
    answers += [(400, {"error": {"code": "json_validate_failed"}}), said({"verdict": "same"}), said(SAME, "length")]
    with pytest.raises(CallFailed, match="did not fit"):
        criticise()
    assert len(sent) == 3


def test_each_model_has_its_own_minute_cap():
    assert llm.Text(False).limits.per_minute == 7_800 and llm.Text(True).limits.per_minute == 5_300


@pytest.mark.parametrize("letter, count", [("D", 500), ("\u0939", 500), ("\u0939", 29)])
def test_a_big_catalog_still_fits_in_one_minute(monkeypatch, letter, count):
    seen = []
    monkeypatch.setattr(planner, "ask", lambda mode, call, q, check:
                        seen.append((q.facts["products"], llm.Text(False).size(q.rules, q.facts, [], base.strict_schema(q.answer_type)) + q.max_answer_tokens)) or Picks.model_construct(picks=[]))
    planner.pick_products("live", None, [{"product_id": i, "title": letter * 40, "description": letter * 600, "tags": letter * 200, "photo": str(i)} for i in range(count)])
    products, tokens = seen[0]
    assert tokens <= settings.tokens_per_minute and len(products) >= 29
