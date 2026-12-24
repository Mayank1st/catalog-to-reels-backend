"""Every AI call goes through `call_with_budget`. It does five things:

1. stops duplicates    each attempt has a unique key, so a restart never repeats a finished call
2. holds the budget    the units are booked before the provider is contacted
3. calls the provider
4. retries             at most 3 attempts, with a wait in between
5. logs                the booking row in `ai_calls` is also the log row

The state of a row:  reserved -> submitted (the job id is known) -> succeeded, failed or lost
"lost" means we cannot know whether the provider did the work, so its units stay spent.
"""
import hashlib
import json
import logging
import random
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

import httpx
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import settings
from app.core.exceptions import CallFailed, NotRun
from app.db.session import read, write
from app.integrations.base import MAX_WAIT
from app.models import AiCall
from app.repositories import ai_call as ai_call_repository
from app.repositories import base as base_repository
from app.repositories import reel as reel_repository
from app.schemas.ai_call import CallRequest

log = logging.getLogger("ledger")

BACKOFF = (2, 8)  # seconds to wait before attempts 2 and 3
ONE_DAY = 24 * 3600
# Two seconds more than a minute, because two requests may not take equally long to arrive
ONE_MINUTE = 62


class Job:
    """What a slow provider saves on the way, so that a restart can collect the result."""

    def __init__(self, row: AiCall):
        self.brand_id = row.brand_id
        self.row_id = row.id
        self.id = row.provider_job_id
        self.url = row.result_url
        self.started_at = datetime.fromisoformat(row.started_at)

    def save_job_id(self, job_id: str) -> None:
        self.id = job_id
        self._update_row(state="submitted", provider_job_id=job_id)

    def save_result_url(self, url: str) -> None:
        self.url = url
        self._update_row(result_url=url)

    def _update_row(self, **values) -> None:
        with write() as db:
            base_repository.update_row(db, AiCall, self.brand_id, self.row_id, **values)


# Calls the provider. Returns its result, and the tokens it really used (None if it does not count tokens)
CallProvider = Callable[[Job], tuple[dict, int | None]]

# Tells the screen about a retry: attempt number, when it starts, and what went wrong
OnRetry = Callable[[int, str | None, str | None], None]


@dataclass
class Outcome:
    """How one attempt ended. `error` is None if it worked."""

    result: dict | None = None
    error: str | None = None
    can_retry: bool = True
    retry_after: float | None = None


def call_with_budget(
    request: CallRequest, call_provider: CallProvider, on_retry: OnRetry | None = None
) -> dict:
    """Return the provider's result, or raise CallFailed when no attempt worked."""
    error = "no attempt was made"

    for attempt in range(1, settings.max_attempts + 1):
        try:
            row, is_new = _book_units(request, attempt)
        except NotRun as refusal:  # no budget left
            raise CallFailed(str(refusal)) from refusal

        # This attempt was already made before a restart
        if row.state == "succeeded":
            return row.result
        if row.state in ("failed", "lost"):
            error = row.error
            if request.scarce and row.units > 0:
                break
            continue
        # A scarce provider saves a job id before it sends anything. So its row without a job id
        # was never sent, and it is safe to send it now. For all others we cannot know.
        if row.state == "reserved" and not is_new and not request.scarce:
            _finish_row(row, "lost", error="stopped before the provider answered")
            error = "the app stopped during the call"
            continue

        outcome = _run_attempt(row, request, call_provider)
        if outcome.error is None:
            if on_retry:
                on_retry(attempt, None, None)  # clears an earlier error from the screen
            return outcome.result

        error = outcome.error
        if not outcome.can_retry:
            break
        if attempt < settings.max_attempts:
            _wait_before_next_attempt(attempt, outcome, on_retry)

    raise CallFailed(error)


# ---------- Step 1 and 2: the duplicate key and the budget ----------

def _make_key(request: CallRequest, attempt: int) -> str:
    """The same call and attempt always give the same key. The database allows each key only once."""
    parts = [
        request.brand_id,
        request.batch_id,
        request.run,
        request.purpose,
        request.target,
        request.model,
        attempt,
    ]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _book_units(request: CallRequest, attempt: int) -> tuple[AiCall, bool]:
    """Return (row, is_new). Waits here while this minute is full."""
    key = _make_key(request, attempt)
    while True:
        # "Is there room?" and "book it" are in one write transaction, so two threads can never
        # both take the last units
        with write() as db:
            existing_row = ai_call_repository.get_by_key(db, key)
            if existing_row is not None:
                return existing_row, False

            _check_day_limit(db, request)
            _check_batch_limit(db, request)
            if _has_room_this_minute(db, request):
                row = _create_row(request, key, attempt)
                db.add(row)
                return row, True
        time.sleep(1)


def _check_day_limit(db: Session, request: CallRequest) -> None:
    if request.limits.per_day is None:
        return
    promised = 0
    if request.keep_promised_clips:
        waiting_shots = reel_repository.count_shots_waiting_for_video(
            db, request.brand_id, request.batch_id
        )
        promised = waiting_shots * settings.clip_units

    used = get_units_used_today(db, request.model)
    if used + request.units + promised > request.limits.per_day:
        message = f"no {request.provider} {request.limits.unit} left today"
        raise NotRun(message, final=True)


def _check_batch_limit(db: Session, request: CallRequest) -> None:
    if request.batch_cap is None:
        return
    used = ai_call_repository.sum_units_of_batch(
        db, request.brand_id, request.batch_id, request.purpose
    )
    if used + request.units > request.batch_cap:
        raise NotRun(f"this batch has used its {request.purpose} allowance", final=True)


def _has_room_this_minute(db: Session, request: CallRequest) -> bool:
    per_minute = request.limits.per_minute
    if per_minute is None:
        return True
    if request.units > per_minute:  # it would wait for ever
        message = f"one call of {request.units:g} {request.limits.unit} is over the limit for a minute"
        raise NotRun(message, final=True)

    one_minute_ago = clock.from_now(-ONE_MINUTE)
    used = ai_call_repository.sum_units_since(db, request.model, one_minute_ago)
    return used + request.units <= per_minute


def _create_row(request: CallRequest, key: str, attempt: int) -> AiCall:
    return AiCall(
        idem_key=key,
        brand_id=request.brand_id,
        batch_id=request.batch_id,
        shot_id=request.shot_id,
        purpose=request.purpose,
        provider=request.provider,
        model=request.model,
        attempt=attempt,
        state="reserved",
        unit=request.limits.unit,
        units=request.units,
        started_at=clock.now(),
    )


# ---------- Step 3: one attempt ----------

def _run_attempt(row: AiCall, request: CallRequest, call_provider: CallProvider) -> Outcome:
    """Call the provider once, and save how it ended and what it cost."""
    try:
        result, tokens = call_provider(Job(row))
    except NotRun as refusal:  # the provider did no work, so the units go back
        error = str(refusal)
        _finish_row(row, "failed", error=error, units=0)
        return Outcome(
            error=error, can_retry=not refusal.final, retry_after=refusal.retry_after
        )
    except httpx.TransportError as problem:  # we do not know if the provider did the work
        error = f"no answer ({type(problem).__name__})"
        _finish_row(row, "lost", error=error)
        return Outcome(error=error, can_retry=not request.scarce)
    except Exception as problem:  # a bad answer or a provider error: the units are spent
        error = f"{type(problem).__name__}: {problem}"[:300]
        _finish_row(row, "failed", error=error)
        return Outcome(error=error, can_retry=not request.scarce)

    # Tokens were booked as an estimate. Now the real number is known, if the service counts that way
    units = row.units
    if tokens and request.limits.usage_is_exact:
        units = tokens
    _finish_row(row, "succeeded", result=result, tokens=tokens, units=units)
    return Outcome(result=result)


def _finish_row(row: AiCall, state: str, **values) -> None:
    with write() as db:
        base_repository.update_row(
            db, AiCall, row.brand_id, row.id, state=state, ended_at=clock.now(), **values
        )

    units = values.get("units", row.units)
    message = f"{row.purpose} {row.provider}/{row.model} attempt {row.attempt} {state}: {units:g} {row.unit}"
    if "error" in values:
        message += f" ({values['error']})"
    log.info(message)


# ---------- Step 4: the wait before a retry ----------

def _wait_before_next_attempt(attempt: int, outcome: Outcome, on_retry: OnRetry | None) -> None:
    if outcome.retry_after:
        seconds = outcome.retry_after  # the provider said how long
    else:
        # A little random, so that several shots do not all try again at the same moment
        seconds = BACKOFF[attempt - 1] * random.uniform(0.8, 1.2)
    seconds = min(seconds, MAX_WAIT)

    next_attempt = attempt + 1
    if on_retry:
        on_retry(next_attempt, clock.from_now(seconds), outcome.error)
    time.sleep(seconds)
    if on_retry:
        on_retry(next_attempt, None, outcome.error)


# ---------- What is left today ----------

def get_units_used_today(db: Session, model: str) -> float:
    one_day_ago = clock.from_now(-ONE_DAY)
    return ai_call_repository.sum_units_since(db, model, one_day_ago)


def get_units_left_today(model: str, per_day: float) -> float:
    with read() as db:
        return per_day - get_units_used_today(db, model)
