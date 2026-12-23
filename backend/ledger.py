"""Every AI call goes through `call`. It books the budget, stops duplicates, retries and logs.

A row is written before the provider is contacted:
    reserved -> submitted (job id known) -> succeeded | failed | lost
"lost" means we cannot know whether the provider did the work, so its units stay spent.
"""
import hashlib
import json
import logging
import random
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

import httpx

from . import config, db

log = logging.getLogger("ledger")
BACKOFF = (2, 8)  # seconds before attempts 2 and 3
MAX_WAIT = 60
MINUTE = 62  # seconds; two more, because two requests may not take equally long to arrive


class NotRun(Exception):
    """The provider refused before doing any work, so the units go back."""

    def __init__(self, message: str, retry_after: float | None = None, final: bool = False):
        super().__init__(message)
        self.retry_after, self.final = retry_after, final


class BadResponse(Exception):
    """The provider answered, but not with something we can use. The units are spent."""


class CallFailed(Exception):
    """Every allowed attempt failed. The caller picks the visible fallback."""


@dataclass
class Scope:
    """Whom a call is for. Together with the attempt it is the duplicate key."""
    brand_id: int
    batch_id: int
    target: str  # for example "shot:12:clip1"
    run: int = 1  # goes up when a person retries a failed batch
    shot_id: int | None = None


@dataclass
class Limits:
    unit: str
    per_day: float | None = None
    per_minute: float | None = None


class Job:
    """What a slow provider must save so that a restart can collect the result."""

    def __init__(self, row):
        self.row_id, self.id, self.url = row["id"], row["provider_job_id"], row["result_url"]
        self.started_at = datetime.fromisoformat(row["started_at"])

    def submitted(self, job_id: str) -> None:
        self.id = job_id
        db.update("ai_calls", self.row_id, state="submitted", provider_job_id=job_id)

    def finished_at_url(self, url: str) -> None:
        self.url = url
        db.update("ai_calls", self.row_id, result_url=url)


def used_today(con, model: str) -> float:
    since = db.stamp(datetime.now(timezone.utc) - timedelta(hours=24))
    return con.execute("SELECT COALESCE(SUM(units), 0) FROM ai_calls WHERE model = ? AND started_at > ?",
                       (model, since)).fetchone()[0]


def _reserve(scope: Scope, key: str, purpose: str, provider: str, model: str, attempt: int, units: float,
             limits: Limits, batch_cap: float | None, leave: Callable):
    """Return (row, is_new), or the seconds to wait before asking again, when this minute is full. All in one transaction."""
    with db.write() as con:
        row = con.execute("SELECT * FROM ai_calls WHERE idem_key = ?", (key,)).fetchone()
        if row:
            return row, False
        if limits.per_day is not None and used_today(con, model) + units + leave(con) > limits.per_day:
            raise NotRun(f"no {provider} {limits.unit} left today", final=True)
        if batch_cap is not None:
            spent = con.execute("SELECT COALESCE(SUM(units), 0) FROM ai_calls WHERE batch_id = ? AND purpose = ?",
                                (scope.batch_id, purpose)).fetchone()[0]
            if spent + units > batch_cap:
                raise NotRun(f"this batch has used its {purpose} allowance", final=True)
        if limits.per_minute is not None:
            if units > limits.per_minute:
                raise NotRun(f"one call of {units:g} {limits.unit} is over the limit for a minute", final=True)
            recent = con.execute("SELECT COALESCE(SUM(units), 0) FROM ai_calls WHERE model = ? AND started_at > ?",
                                 (model, db.stamp(datetime.now(timezone.utc) - timedelta(seconds=MINUTE)))).fetchone()[0]
            if recent + units > limits.per_minute:
                return 1.0
        row_id = con.execute(
            "INSERT INTO ai_calls (idem_key, brand_id, batch_id, shot_id, purpose, provider, model, attempt, state,"
            " unit, units, started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'reserved', ?, ?, ?)",
            (key, scope.brand_id, scope.batch_id, scope.shot_id, purpose, provider, model, attempt, limits.unit, units,
             db.now())).lastrowid
        return con.execute("SELECT * FROM ai_calls WHERE id = ?", (row_id,)).fetchone(), True


def _finish(row_id: int, state: str, **values) -> None:
    db.update("ai_calls", row_id, state=state, ended_at=db.now(), **values)
    row = db.one("SELECT * FROM ai_calls WHERE id = ?", row_id)
    log.info("%s %s/%s attempt %s %s: %g %s%s", row["purpose"], row["provider"], row["model"], row["attempt"], state,
             row["units"], row["unit"], f" ({row['error']})" if row["error"] else "")


def call(scope: Scope, purpose: str, provider: str, model: str, units: float, limits: Limits,
         do: Callable[[Job], tuple[dict, int | None]], batch_cap: float | None = None,
         leave: Callable[[sqlite3.Connection], float] = lambda con: 0,
         on_retry: Callable[[int, str | None, str | None], None] = lambda attempt, at, error: None, scarce: bool = False) -> dict:
    """Run `do` at most MAX_ATTEMPTS times. `do` returns (result, tokens or None). Units in tokens are an estimate until then.

    `batch_cap` limits the units of this purpose in one batch. `leave` says how many units today are promised to others.
    `scarce` is for video. Once units are spent, there is no other try, so a retry can never use up another shot's clip.
    Its provider saves a job id before it sends, so a row without one was never sent, and we send it now.
    """
    error = "no attempt was made"
    for attempt in range(1, config.MAX_ATTEMPTS + 1):
        key = hashlib.sha256(json.dumps(
            [scope.brand_id, scope.batch_id, scope.run, purpose, scope.target, model, attempt]).encode()).hexdigest()
        try:
            while isinstance(found := _reserve(scope, key, purpose, provider, model, attempt, units, limits, batch_cap, leave),
                             float):
                time.sleep(found)
        except NotRun as e:
            raise CallFailed(str(e)) from e
        row, new = found
        if row["state"] == "succeeded":
            return json.loads(row["result"])
        if not new and row["state"] == "reserved" and not scarce:  # we died during the call
            _finish(row["id"], "lost", error="stopped before the provider answered")
            error = "the app stopped during the call"
            continue
        if row["state"] in ("failed", "lost"):
            error = row["error"]
            if scarce and row["units"]:
                break
            continue

        retry_after, final = None, scarce
        try:
            result, tokens = do(Job(row))
            real = {"units": tokens} if tokens and limits.unit == "tokens" else {}
            _finish(row["id"], "succeeded", result=json.dumps(result), tokens=tokens, **real)
            on_retry(attempt, None, None)
            return result
        except NotRun as e:
            error, retry_after, final = str(e), e.retry_after, e.final
            _finish(row["id"], "failed", units=0, error=error)
        except httpx.TransportError as e:
            error = f"no answer ({type(e).__name__})"
            _finish(row["id"], "lost", error=error)
        except Exception as e:  # a bad reply or a provider error; either way the units are spent
            error = f"{type(e).__name__}: {e}"[:300]
            _finish(row["id"], "failed", error=error)
        if final:
            break
        if attempt < config.MAX_ATTEMPTS:
            wait = min(MAX_WAIT, retry_after or BACKOFF[attempt - 1] * random.uniform(0.8, 1.2))
            on_retry(attempt + 1, db.stamp(datetime.now(timezone.utc) + timedelta(seconds=wait)), error)
            time.sleep(wait)
            on_retry(attempt + 1, None, error)
    raise CallFailed(error)
