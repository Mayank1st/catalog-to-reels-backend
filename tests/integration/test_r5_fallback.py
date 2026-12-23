"""R5: provider trouble ends in a capped retry and then something visible, never a silent pass."""
import time

import httpx
import pytest
import sql
from app.core.config import settings
from app.core.exceptions import BadResponse, CallFailed, NotRun
from app.integrations import fakes
from app.integrations.base import Limits, check
from app.media import voice
from app.services import ledger
from conftest import finished, start


def fail_with(error):
    def broken(*args, **kwargs):
        raise error
    return broken


def flat(batch):
    return [s for r in batch["reels"] for s in r["shots"]]


@pytest.mark.parametrize("error, tries, units", [
    (NotRun("429 rate_limit_exceeded"), 9, 0),
    (NotRun("daily quota is used up", final=True), 3, 0),  # not worth retrying
    (httpx.ReadTimeout("slow"), 3, 135),  # unknown outcome: units stay spent, so the batch cap stops more tries
    (BadResponse("not a video"), 3, 135),
])
def test_video_failure_falls_back_to_cheap_motion(a, monkeypatch, error, tries, units):
    monkeypatch.setattr(fakes.video, "generate", fail_with(error))
    batch = finished(a, start(a))
    asked = [s for s in flat(batch) if s["note"]]
    assert len(asked) == 3 and all(s["decision"] == "cheap" and "Using cheap motion" in s["decision_reason"] for s in asked)
    assert [r["state"] for r in batch["reels"]] == ["ready"] * 5
    row = sql.one("SELECT COUNT(*) AS n, SUM(units) AS u FROM ai_calls WHERE purpose = 'video'")
    assert (row["n"], row["u"]) == (tries, units)


def test_critic_failure_needs_a_person(a, monkeypatch):
    ask = fakes.text.ask

    def only_critic_fails(purpose, *rest):
        if purpose == "critic":
            raise NotRun("429")
        return ask(purpose, *rest)

    monkeypatch.setattr(fakes.text, "ask", only_critic_fails)
    batch = finished(a, start(a))
    assert {s["state"] for s in flat(batch)} == {"needs_person"}
    assert {c["verdict"] for s in flat(batch) for c in s["critic_results"]} == {None}
    assert all(r["state"] == "needs_person" and r["video_url"] for r in batch["reels"])  # still there to watch


def test_planner_failure_stops_the_batch_and_retry_finishes_it(a, monkeypatch):
    ask = fakes.text.ask
    monkeypatch.setattr(fakes.text, "ask", fail_with(NotRun("429")))
    batch = finished(a, start(a))
    assert batch["state"] == "failed" and "planner" in batch["error"] and "429" in batch["error"]
    assert sql.one("SELECT COUNT(*) FROM ai_calls")[0] == settings.max_attempts
    monkeypatch.setattr(fakes.text, "ask", ask)
    assert a.post(f"/api/batches/{batch['id']}/retry").status_code == 202
    assert finished(a, batch["id"])["state"] == "review"
    assert a.post(f"/api/batches/{batch['id']}/retry").status_code == 409


def test_one_director_failure_leaves_the_other_reels_alone(a, monkeypatch):
    ask = fakes.text.ask
    monkeypatch.setattr(fakes.text, "ask", lambda purpose, rules, facts, *rest: ({"shots": []}, None)
                        if purpose == "director" and facts["title"] == "Frontpack" else ask(purpose, rules, facts, *rest))
    states = {r["product"]["title"]: r["state"] for r in finished(a, start(a))["reels"]}
    assert states.pop("Frontpack") == "needs_person" and set(states.values()) == {"ready"}


def test_voice_failure_needs_a_person_and_has_no_file(a, monkeypatch):
    monkeypatch.setattr(voice, "speak", fail_with(RuntimeError("no voice")))
    for r in finished(a, start(a))["reels"]:
        assert r["state"] == "needs_person" and r["video_url"] is None and "no voice" in r["error"]
        assert a.post(f"/api/reels/{r['id']}/decision", json={"decision": "approved"}).status_code == 409


def test_a_bad_reply_is_retried_then_used(a, monkeypatch):
    ask, bad = fakes.text.ask, [{"picks": []}]
    monkeypatch.setattr(fakes.text, "ask", lambda purpose, *rest: (bad.pop(), None) if bad and purpose == "planner" else ask(purpose, *rest))
    assert finished(a, start(a))["state"] == "review"
    assert [r["state"] for r in sql.rows("SELECT state FROM ai_calls WHERE purpose = 'planner' ORDER BY id")] == ["failed", "succeeded"]


def test_waits_grow_and_follow_retry_after(monkeypatch):
    waits = []
    monkeypatch.setattr(ledger, "BACKOFF", (2, 8))
    monkeypatch.setattr(time, "sleep", waits.append)
    go = lambda target, error: pytest.raises(CallFailed, ledger.call, ledger.Scope(1, 1, target), "x", "p", "m", 1, Limits("u"), fail_with(error))
    go("a", NotRun("429"))
    assert 1.6 <= waits[0] <= 2.4 and 6.4 <= waits[1] <= 9.6 and len(waits) == 2
    go("b", NotRun("429", retry_after=17))
    go("c", NotRun("429", retry_after=900))
    assert waits[2:] == [17, 17, 60, 60]


@pytest.mark.parametrize("status, body, headers, final, wait", [
    (429, {"error": {"code": "rate_limit_exceeded"}}, {"retry-after": "7"}, False, 7),
    (429, {}, {"retry-after": "7.5"}, False, 7.5),
    (429, {}, {"retry-after": "1800"}, True, 1800),  # the day's limit: waiting a minute does not help
    (413, {}, {}, True, None),
    (429, {"error": {"code": "rate_limit_exceeded"}}, {}, False, 30),  # two such waits outlast a per-minute limit
    (403, {}, {}, True, None),
    (503, {}, {}, False, None),
])
def test_real_adapters_read_refusals(status, body, headers, final, wait):
    with pytest.raises(NotRun) as e:
        check(httpx.Response(status, json=body, headers=headers))
    assert (e.value.final, e.value.retry_after) == (final, wait)
