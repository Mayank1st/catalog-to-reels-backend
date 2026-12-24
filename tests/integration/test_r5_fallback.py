"""Rule 5: provider trouble ends in a few retries and then something visible, never a silent pass."""
import time

import httpx
import pytest
import sql
from app.core.config import settings
from app.core.exceptions import BadResponse, CallFailed, NotRun
from app.integrations import fakes
from app.integrations.base import check_response
from app.media import voice
from app.services import ledger
from conftest import all_shots, call_request, finished, start


def fail_with(error):
    """A function that takes anything and always fails."""

    def broken(*args, **kwargs):
        raise error

    return broken


@pytest.mark.parametrize("error, attempts, units", [
    # Refused, so free: each of the 3 shots tries 3 times
    (NotRun("429 rate_limit_exceeded"), 9, 0),
    # Free, but trying again would not help
    (NotRun("daily quota is used up", final=True), 3, 0),
    # The provider may have done the work: the units are spent, and there is no second try
    (httpx.ReadTimeout("slow"), 3, 135),
    (BadResponse("not a video"), 3, 135),
])
def test_video_failure_falls_back_to_cheap_motion(a, monkeypatch, error, attempts, units):
    monkeypatch.setattr(fakes.video, "generate", fail_with(error))
    batch = finished(a, start(a))

    failed_shots = [shot for shot in all_shots(batch) if shot["note"]]
    assert len(failed_shots) == 3
    for shot in failed_shots:
        assert shot["decision"] == "cheap"
        assert "Using cheap motion" in shot["decision_reason"]
    for reel in batch["reels"]:
        assert reel["state"] == "ready"

    row = sql.one(
        "SELECT COUNT(*) AS attempts, SUM(units) AS units FROM ai_calls WHERE purpose = 'video'"
    )
    assert row["attempts"] == attempts
    assert row["units"] == units


def test_critic_failure_needs_a_person(a, monkeypatch):
    real_ask = fakes.text.ask

    def only_the_critic_fails(purpose, *others):
        if purpose == "critic":
            raise NotRun("429")
        return real_ask(purpose, *others)

    monkeypatch.setattr(fakes.text, "ask", only_the_critic_fails)
    batch = finished(a, start(a))

    for shot in all_shots(batch):
        assert shot["state"] == "needs_person"
        for critic_result in shot["critic_results"]:
            assert critic_result["verdict"] is None  # not checked, so not passed
    for reel in batch["reels"]:
        assert reel["state"] == "needs_person"
        assert reel["video_url"]  # the person can still watch it


def test_planner_failure_stops_the_batch_and_retry_finishes_it(a, monkeypatch):
    real_ask = fakes.text.ask
    monkeypatch.setattr(fakes.text, "ask", fail_with(NotRun("429")))
    batch = finished(a, start(a))
    assert batch["state"] == "failed"
    assert "planner" in batch["error"]
    assert "429" in batch["error"]
    assert sql.one("SELECT COUNT(*) FROM ai_calls")[0] == settings.max_attempts

    monkeypatch.setattr(fakes.text, "ask", real_ask)  # the provider works again
    retry_url = f"/api/batches/{batch['id']}/retry"
    assert a.post(retry_url).status_code == 202
    assert finished(a, batch["id"])["state"] == "review"
    assert a.post(retry_url).status_code == 409  # only a failed batch can be retried


def test_one_director_failure_leaves_the_other_reels_alone(a, monkeypatch):
    real_ask = fakes.text.ask

    def fail_for_one_product(purpose, rules, facts, *others):
        if purpose == "director" and facts["title"] == "Frontpack":
            return {"shots": []}, None  # an answer without shots is refused
        return real_ask(purpose, rules, facts, *others)

    monkeypatch.setattr(fakes.text, "ask", fail_for_one_product)
    batch = finished(a, start(a))

    states = {reel["product"]["title"]: reel["state"] for reel in batch["reels"]}
    assert states.pop("Frontpack") == "needs_person"
    assert set(states.values()) == {"ready"}


def test_voice_failure_needs_a_person_and_has_no_file(a, monkeypatch):
    monkeypatch.setattr(voice, "speak", fail_with(RuntimeError("no voice")))
    batch = finished(a, start(a))
    for reel in batch["reels"]:
        assert reel["state"] == "needs_person"
        assert reel["video_url"] is None
        assert "no voice" in reel["error"]
        # A reel without a file cannot be approved
        reply = a.post(f"/api/reels/{reel['id']}/decision", json={"decision": "approved"})
        assert reply.status_code == 409


def test_a_bad_reply_is_retried_then_used(a, monkeypatch):
    real_ask = fakes.text.ask
    bad_replies = [{"picks": []}]

    def first_planner_reply_is_bad(purpose, *others):
        if purpose == "planner" and bad_replies:
            return bad_replies.pop(), None
        return real_ask(purpose, *others)

    monkeypatch.setattr(fakes.text, "ask", first_planner_reply_is_bad)
    assert finished(a, start(a))["state"] == "review"

    rows = sql.rows("SELECT state FROM ai_calls WHERE purpose = 'planner' ORDER BY id")
    assert [row["state"] for row in rows] == ["failed", "succeeded"]


def test_waits_grow_and_follow_retry_after(monkeypatch):
    waits = []
    monkeypatch.setattr(ledger, "BACKOFF", (2, 8))
    monkeypatch.setattr(time, "sleep", waits.append)  # write the wait down instead of waiting

    def call_and_fail(target, error):
        with pytest.raises(CallFailed):
            ledger.call_with_budget(call_request(target), fail_with(error))

    # About 2 s, then about 8 s, each up to 20% shorter or longer
    call_and_fail("a", NotRun("429"))
    assert len(waits) == 2
    assert 1.6 <= waits[0] <= 2.4
    assert 6.4 <= waits[1] <= 9.6

    # The provider says how long to wait. We follow it, but never longer than a minute
    waits.clear()
    call_and_fail("b", NotRun("429", retry_after=17))
    assert waits == [17, 17]
    waits.clear()
    call_and_fail("c", NotRun("429", retry_after=900))
    assert waits == [60, 60]


@pytest.mark.parametrize("status, headers, final, wait", [
    (429, {"retry-after": "7"}, False, 7),
    (429, {"retry-after": "7.5"}, False, 7.5),
    (429, {"retry-after": "1800"}, True, 1800),  # the day's limit: waiting a minute does not help
    (429, {}, False, 30),  # it does not say how long
    (413, {}, True, None),
    (403, {}, True, None),
    (503, {}, False, None),
])
def test_real_adapters_read_refusals(status, headers, final, wait):
    with pytest.raises(NotRun) as caught:
        check_response(httpx.Response(status, json={}, headers=headers))
    assert caught.value.final == final
    assert caught.value.retry_after == wait
    if status == 429:
        assert str(caught.value) == ("today's free limit is used up" if final else "429 too many requests")
