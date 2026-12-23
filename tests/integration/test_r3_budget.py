"""Rule 3: video units never pass the limit, however many products run at once."""
import threading
from datetime import datetime, timedelta

import httpx
import pytest
import sql
from app.core import clock
from app.core.config import settings
from app.core.exceptions import CallFailed, NotRun
from app.integrations import fakes
from app.integrations.base import Limits
from app.services import ledger
from conftest import all_shots, call_request, finished, provider_calls, start


def ask_at_the_same_moment(day_limit, workers, call_provider, batch_cap=None) -> tuple[int, int]:
    """Every worker asks for one clip of 45 units. Returns how many got it, and how many did not."""
    all_ready = threading.Barrier(workers)  # holds every thread until the last one is ready
    results = []

    def ask_for_a_clip(number):
        limits = Limits("GPU-seconds", per_day=day_limit)
        request = call_request(f"shot:{number}", "video", 45, limits, batch_cap=batch_cap)
        all_ready.wait()
        try:
            ledger.call_with_budget(request, call_provider)
            results.append("got it")
        except CallFailed:
            results.append("refused")

    threads = [threading.Thread(target=ask_for_a_clip, args=(n,)) for n in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results.count("got it"), results.count("refused")


def get_booked_units() -> float:
    return sql.one("SELECT SUM(units) FROM ai_calls")[0]


def succeed(job):
    return {}, None


@pytest.mark.parametrize("workers", [5, 20])
def test_budget_for_two_gives_exactly_two_calls(workers):
    calls = []

    def call_provider(job):
        calls.append(job)
        return {}, None

    got_it, refused = ask_at_the_same_moment(90, workers, call_provider)  # 90 = two clips
    assert len(calls) == 2
    assert got_it == 2
    assert refused == workers - 2
    assert get_booked_units() == 90


def test_batch_cap_holds_too():
    got_it, _ = ask_at_the_same_moment(270, 5, succeed, batch_cap=135)
    assert got_it == 3


def test_tokens_are_paced_by_the_minute_and_corrected_afterwards(monkeypatch):
    """Three critic checks do not fit in one minute, so the third waits.
    In this test, a sleep only moves the clock, so nobody really waits."""
    clock_ahead = 0

    class TestClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=clock_ahead)

    def sleep(seconds):
        nonlocal clock_ahead
        clock_ahead += seconds

    monkeypatch.setattr(clock, "datetime", TestClock)
    monkeypatch.setattr(ledger.time, "sleep", sleep)
    limits = Limits("tokens", per_day=195_000, per_minute=7_800)
    sent_at = []

    def call_provider(job):
        sent_at.append(clock_ahead)
        return {}, 2900  # it really used 2,900 tokens

    for number in range(3):
        request = call_request(f"shot:{number}", "critic", 3700, limits)  # booked as 3,700
        ledger.call_with_budget(request, call_provider)

    assert sent_at[1] == 0  # two fit in the first minute
    assert 60 <= sent_at[2] <= 64  # the third had to wait for the next one
    assert get_booked_units() == 3 * 2900  # the real numbers replaced the estimates

    # A call that is too large for any minute must fail at once, not wait for ever
    too_large = call_request("big", "critic", 8000, limits)
    with pytest.raises(CallFailed, match="over the limit for a minute"):
        ledger.call_with_budget(too_large, call_provider)


def test_unknown_outcomes_stay_spent():
    """After a timeout, the provider may have done the work. So those units are gone."""
    calls = []

    def time_out(job):
        calls.append(job)
        raise httpx.ReadTimeout("slow")

    ask_at_the_same_moment(90, 5, time_out)
    assert len(calls) == 2
    assert get_booked_units() == 90


def test_refused_calls_give_their_units_back():
    def refuse(job):
        raise NotRun("429")

    ask_at_the_same_moment(90, 1, refuse)
    assert get_booked_units() == 0


@pytest.mark.parametrize("day_limit, clips", [(270, 3), (90, 2), (44, 0)])
def test_a_whole_batch_stays_inside_the_limit(a, monkeypatch, day_limit, clips):
    monkeypatch.setattr(fakes.video, "limits", Limits("GPU-seconds", per_day=day_limit))
    batch = finished(a, start(a))

    video_shots = [shot for shot in all_shots(batch) if shot["decision"] == "video"]
    assert len(provider_calls("video")) == clips
    assert len(video_shots) == clips
    for reel in batch["reels"]:  # a shot without video uses cheap motion, so every reel is ready
        assert reel["state"] == "ready"

    video_quota = a.get("/api/quota").json()["providers"][0]
    assert video_quota["left"] == day_limit - clips * settings.clip_units
    assert video_quota["left"] >= 0
