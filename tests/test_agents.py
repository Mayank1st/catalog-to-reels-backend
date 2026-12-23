"""P2 to P4: what the agents may answer, and how code spends on it."""
import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from backend import agents, audio, config, db, ledger, providers, render
from conftest import ROOT, finished, start

BOOT = {"title": "Boot", "price": "180.00", "currency": "CAD"}


def shot(**over):
    return agents.ShotPlan(**{"role": "hook", "on_screen_text": "Look", "voice_over": "Look at how this one is made.", "motion_prompt": "x",
                              "cheap_motion": "pan", "seconds": 3.5, **over})


@pytest.mark.parametrize("words", ["Yours today for only $180 at last", "It is 180 dollars at the store today", "This boot is now CAD 180.00", "There is no price in this line"])
def test_true_prices_pass(words):
    agents._check_shot(shot(voice_over=words), BOOT)


@pytest.mark.parametrize("over", [{"voice_over": "This pair is now yours for $90"}, {"on_screen_text": "CAD 90"}, {"voice_over": "It is one hundred eighty dollars today"},
                                  {"voice_over": "Too short"}, {"voice_over": "word " * 13},
                                  {"on_screen_text": "one two three four five six seven"}])
def test_wrong_prices_and_long_text_fail(over):
    with pytest.raises(ledger.BadResponse):
        agents._check_shot(shot(**over), BOOT)


@pytest.mark.parametrize("said", ["Boot. $180.", "Boot. 180 dollars.", "Boot. CAD 180.00.", "Boot. 180 Canadian dollars.", "Boot. CAD 180."])
def test_a_price_is_always_written_the_same_way(said):
    assert agents._tidy(shot(role="cta", voice_over=said), BOOT).voice_over == "Boot. CAD 180."


def test_captions_and_price_tag_show_the_same_price(a):
    for r in finished(a, start(a))["reels"]:
        assert r["shots"][2]["voice_over"].endswith(agents.money(r["product"]) + ". Shop now.")


def test_a_batch_has_5_reasoned_picks_and_15_reasoned_decisions(a):
    batch = finished(a, start(a))
    assert [r["rank"] for r in batch["reels"]] == [1, 2, 3, 4, 5] and all(r["reason"] for r in batch["reels"])
    assert len({r["product"]["photo_url"].split("v=")[1] for r in batch["reels"]}) == 5
    for r in batch["reels"]:
        assert [s["role"] for s in r["shots"]] == ["hook", "hero", "cta"]
        assert 10 <= sum(s["seconds"] for s in r["shots"]) <= 15
    shots = [s for r in batch["reels"] for s in r["shots"]]
    assert len(shots) == 15 and all(s["decision_reason"] for s in shots)
    assert [r["shots"][1]["decision"] for r in batch["reels"]] == ["video", "video", "video", "cheap", "cheap"]
    assert "Ranked 4th; the limit is 3" in batch["reels"][3]["shots"][1]["decision_reason"]


def test_schemas_follow_the_strict_rules():
    def objects(node):
        if isinstance(node, (dict, list)):
            for v in node.values() if isinstance(node, dict) else node:
                yield from objects(v)
        if isinstance(node, dict) and node.get("type") == "object":
            yield node

    for model in (agents.Picks, agents.ReelPlan, agents.ShotPlan, agents.Decisions, agents.Verdict):
        schema = agents._schema(model)
        assert all(o["additionalProperties"] is False and set(o["required"]) == set(o["properties"]) for o in objects(schema))
        assert not any(word in str(schema) for word in ("minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems"))


def test_live_mode_without_keys_fails_loudly():
    with pytest.raises(ledger.NotRun, match="GROQ_API_KEY"):
        providers.Text(True).ask("planner", "", {}, [], {}, 100)


def test_no_env_file_can_make_a_test_live(tmp_path):
    (tmp_path / "backend").mkdir()
    shutil.copy(ROOT / "backend" / "config.py", tmp_path / "backend")
    (tmp_path / ".env").write_text("AI_MODE=live\nGROQ_API_KEY=k\nHF_TOKEN=k\nVIDEO_UNITS_PER_DAY=1\n")
    show = "from backend import config as c; print(c.MODE, c.GROQ_API_KEY + c.HF_TOKEN, c.VIDEO_UNITS_PER_DAY)"
    read = lambda env: subprocess.run([sys.executable, "-c", show], cwd=tmp_path, env=env, capture_output=True, text=True).stdout.split()
    assert read({}) == ["live", "kk", "1"]  # the file is really read
    assert read(dict(os.environ)) == ["fake", "270"]  # what every test, and every process a test starts, gets


SAME = {"verdict": "same", "shape_ok": True, "colour_ok": True, "logo_text_ok": True, "added_objects": [], "issue": None}


@pytest.fixture
def groq(monkeypatch, tmp_path):
    """The real adapter with a stand-in for the network. `answers` holds the next replies; the requests sent are returned."""
    sent, answers = [], []

    def reply(request):
        sent.append(json.loads(request.content))
        status, body = answers.pop(0)
        return httpx.Response(status, json=body)

    monkeypatch.setattr(config, "GROQ_API_KEY", "test")
    monkeypatch.setattr(providers.Text, "transport", httpx.MockTransport(reply))
    monkeypatch.setattr(config, "VISION_TOKENS_PER_MINUTE", None)  # no waiting
    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (1400, 1400)).save(photo)
    return sent, answers, lambda n=0: agents.criticise("live", ledger.Scope(1, 1, f"shot:{n}"), "Boot", "video", "hero", photo, [photo] * 5)


def said(answer, reason="stop", tokens=2900):
    return 200, {"choices": [{"finish_reason": reason, "message": {"content": json.dumps(answer)}}], "usage": {"total_tokens": tokens}}


def test_the_critic_sends_two_pictures_and_books_the_real_tokens(groq):
    sent, answers, criticise = groq
    answers.append(said(SAME))
    assert criticise().passed
    assert [p["type"] for p in sent[0]["messages"][0]["content"]] == ["text", "image_url", "image_url"]
    assert sent[0]["model"] == config.VISION_MODEL and sent[0]["response_format"]["json_schema"]["strict"]
    row = db.one("SELECT * FROM ai_calls")
    assert (row["provider"], row["unit"], row["units"], row["tokens"]) == ("groq", "tokens", 2900, 2900)


def test_a_picture_is_booked_by_its_size(groq):
    photo = config.DATA / "photo.jpg"
    text = providers.Text(True)
    tokens = lambda *pictures: text.size("", {}, pictures, {}) - text.size("", {}, [], {})
    assert (tokens(photo), tokens(photo, photo)) == (576, 2048)  # 768x768 for the director, 1024x1024 each for the critic


def test_bad_answers_are_tried_again_and_never_pass(groq):
    sent, answers, criticise = groq
    answers += [(400, {"error": {"code": "json_validate_failed"}}), said({"verdict": "same"}), said(SAME, "length")]
    with pytest.raises(ledger.CallFailed, match="did not fit"):
        criticise()
    assert len(sent) == 3


def test_each_model_has_its_own_minute_cap():
    assert providers.Text(False).limits.per_minute == 7_800 and providers.Text(True).limits.per_minute == 4_000


@pytest.mark.parametrize("letter, count", [("D", 500), ("\u0939", 500), ("\u0939", 29)])
def test_a_big_catalog_still_fits_in_one_minute(monkeypatch, letter, count):
    seen = []
    monkeypatch.setattr(agents, "_ask", lambda mode, scope, purpose, rules, facts, images, answer, room, check:
                        seen.append((facts["products"], providers.Text(False).size(rules, facts, [], agents._schema(answer)) + room)) or agents.Picks.model_construct(picks=[]))
    agents.plan("live", None, [{"product_id": i, "title": letter * 40, "description": letter * 600, "tags": letter * 200, "photo": str(i)} for i in range(count)])
    products, tokens = seen[0]
    assert tokens <= config.TOKENS_PER_MINUTE and len(products) >= 29


def test_word_times_use_the_script_when_whisper_mishears():
    words = audio.match_words(["Foam", "cushioning"], [("foam", 0.1, 0.3), ("question", 0.3, 0.5), ("ing", 0.5, 1.1)])
    assert [w["word"] for w in words] == ["Foam", "cushioning"] and words[0]["start"] == 0.1 and words[1]["end"] == 1.1


def test_the_price_caption_follows_the_voice():
    heard = [("Boot,", 0.0, 0.5), ("200", 0.8, 1.2), ("Canadian", 1.2, 1.7), ("dollars.", 1.7, 2.1), ("Shop", 2.4, 2.6), ("now.", 2.6, 2.9)]
    words = audio.match_words(["Boot.", "CAD 200.", "Shop", "now."], heard)
    assert [w["start"] for w in words] == [0.0, 0.8, 2.4, 2.6]


@pytest.mark.parametrize("rank", [1, 2])
@pytest.mark.parametrize("name", ["Boot", "Soft Cotton Hoodie in Jam", "The Extraordinarily Comfortable Waterproof Boots"])  # 48 letters, the most
def test_name_price_and_caption_never_touch(name, rank):
    stage = SimpleNamespace(centred=rank == 2, ink="white", price_ink="black")
    assert agents._tidy(shot(role="cta"), {**BOOT, "title": name + " for the Whole Family" * 3}).on_screen_text.startswith(name[:40])
    lines, _, top = render._caption_box([*name.split(), "CAD 1,299.50.", "Shop", "now."], "cta")
    layer = render._text_layer(stage, {"role": "cta", "on_screen_text": name}, "CAD 1,299.50", top)
    slide = 24  # the text starts this much lower
    assert layer.crop((0, round(top) - slide, render.W, round(top) + render.STEP * len(lines) + 40)).getbbox() is None
