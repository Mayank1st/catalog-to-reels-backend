"""R3: video units never pass the limit, however many products run at once."""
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
from conftest import finished, provider_calls, start


def race(limit, workers, do, batch_cap=None):
    """Every worker asks for one 45-unit clip at the same moment."""
    gate, won, lost = threading.Barrier(workers), [], []

    def one(n):
        gate.wait()
        try:
            ledger.call(ledger.Scope(1, 1, f"shot:{n}"), "video", "p", "m", 45, Limits("GPU-seconds", limit), do, batch_cap=batch_cap)
            won.append(n)
        except CallFailed:
            lost.append(n)

    threads = [threading.Thread(target=one, args=(n,)) for n in range(workers)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return won, lost


@pytest.mark.parametrize("workers", [5, 20])
def test_budget_for_two_gives_exactly_two_calls(workers):
    calls = []
    won, lost = race(90, workers, lambda job: (calls.append(1) or {}, None))
    assert len(calls) == len(won) == 2 and len(lost) == workers - 2
    assert sql.one("SELECT SUM(units) FROM ai_calls")[0] == 90


def test_batch_cap_holds_too():
    won, _ = race(270, 5, lambda job: ({}, None), batch_cap=135)
    assert len(won) == 3


def test_tokens_are_paced_by_the_minute_and_corrected_afterwards(monkeypatch):
    """Three critic checks do not fit in one minute, so the third waits. A sleep moves the clock."""
    later, sent = [0], []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=later[0])

    def sleep(seconds):
        later[0] += seconds

    monkeypatch.setattr(clock, "datetime", Clock)
    monkeypatch.setattr(ledger.time, "sleep", sleep)
    limits = Limits("tokens", 195_000, 7_800)
    for n, (booked, real) in enumerate([(3700, 2900)] * 3):
        ledger.call(ledger.Scope(1, 1, f"shot:{n}"), "critic", "p", "m", booked, limits, lambda job: sent.append(later[0]) or ({}, real))
    assert sent[1] == 0 and 60 <= sent[2] <= 64  # two share a minute, the third needs the next one
    assert sql.one("SELECT SUM(units) FROM ai_calls")[0] == 8_700
    with pytest.raises(CallFailed, match="over the limit for a minute"):  # it could never start, so it must not wait
        ledger.call(ledger.Scope(1, 1, "big"), "critic", "p", "m", 8000, limits, lambda job: ({}, 1))


def test_unknown_outcomes_stay_spent():
    calls = []

    def timeout(job):
        calls.append(1)
        raise httpx.ReadTimeout("slow")

    race(90, 5, timeout)
    assert len(calls) == 2 and sql.one("SELECT SUM(units) FROM ai_calls")[0] == 90


def test_refused_calls_give_their_units_back():
    def refused(job):
        raise NotRun("429")

    race(90, 1, refused)
    assert sql.one("SELECT SUM(units) FROM ai_calls")[0] == 0


@pytest.mark.parametrize("limit, clips", [(270, 3), (90, 2), (44, 0)])
def test_a_whole_batch_stays_inside_the_limit(a, monkeypatch, limit, clips):
    monkeypatch.setattr(fakes.video, "limits", Limits("GPU-seconds", limit))
    batch = finished(a, start(a))
    assert len(provider_calls("video")) == clips
    assert sum(s["decision"] == "video" for r in batch["reels"] for s in r["shots"]) == clips
    assert [r["state"] for r in batch["reels"]] == ["ready"] * 5
    video = a.get("/api/quota").json()["providers"][0]
    assert video["left"] == limit - clips * settings.clip_units >= 0
