"""Every AI call goes through `call`. It books the budget, stops duplicates, retries and logs.

A row is written before the provider is contacted:
    reserved -> submitted (job id known) -> succeeded | failed | lost
"lost" means we cannot know whether the provider did the work, so its units stay spent.
"""
import hashlib
import json
import logging
import random
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

import httpx
from sqlalchemy.orm import Session

from app import integrations
from app.core import clock
from app.core.config import settings
from app.core.exceptions import CallFailed, NotRun
from app.db.session import read, write
from app.integrations.base import MAX_WAIT, Limits
from app.models import AiCall
from app.repositories import ai_call, base, reel
from app.schemas.quota import ProviderQuota, Quota

log = logging.getLogger("ledger")
BACKOFF = (2, 8)  # seconds before attempts 2 and 3
MINUTE = 62  # seconds; two more, because two requests may not take equally long to arrive
DAY = 24 * 3600


@dataclass
class Scope:
    """Whom a call is for. Together with the attempt it is the duplicate key."""
    brand_id: int
    batch_id: int
    target: str  # for example "shot:12:clip1"
    run: int = 1  # goes up when a person retries a failed batch
    shot_id: int | None = None


class Job:
    """What a slow provider must save so that a restart can collect the result."""

    def __init__(self, row: AiCall):
        self.brand_id, self.row_id, self.id, self.url = row.brand_id, row.id, row.provider_job_id, row.result_url
        self.started_at = datetime.fromisoformat(row.started_at)

    def submitted(self, job_id: str) -> None:
        self.id = job_id
        self._save(state="submitted", provider_job_id=job_id)

    def finished_at_url(self, url: str) -> None:
        self.url = url
        self._save(result_url=url)

    def _save(self, **values) -> None:
        with write() as db:
            base.change(db, AiCall, self.brand_id, self.row_id, **values)


def used_today(db: Session, model: str) -> float:
    return ai_call.units_since(db, model, clock.from_now(-DAY))


def units_left(model) -> float:
    """What today's limit still allows."""
    with read() as db:
        return model.limits.per_day - used_today(db, model.model)


def promised(brand_id: int, batch_id: int) -> Callable[[Session], float]:
    """For `leave`: units of shots of this batch that were granted video and have not booked it yet. A redo must not take them."""
    return lambda db: settings.clip_units * reel.waiting_for_video(db, brand_id, batch_id)


def _reserve(scope: Scope, key: str, purpose: str, provider: str, model: str, attempt: int, units: float,
             limits: Limits, batch_cap: float | None, leave: Callable[[Session], float]) -> tuple[AiCall, bool] | float:
    """Return (row, is_new), or the seconds to wait before asking again, when this minute is full. All in one transaction."""
    with write() as db:
        if row := ai_call.by_key(db, key):
            return row, False
        if limits.per_day is not None and used_today(db, model) + units + leave(db) > limits.per_day:
            raise NotRun(f"no {provider} {limits.unit} left today", final=True)
        if batch_cap is not None and ai_call.units_of_batch(db, scope.brand_id, scope.batch_id, purpose) + units > batch_cap:
            raise NotRun(f"this batch has used its {purpose} allowance", final=True)
        if limits.per_minute is not None:
            if units > limits.per_minute:
                raise NotRun(f"one call of {units:g} {limits.unit} is over the limit for a minute", final=True)
            if ai_call.units_since(db, model, clock.from_now(-MINUTE)) + units > limits.per_minute:
                return 1.0
        row = AiCall(idem_key=key, brand_id=scope.brand_id, batch_id=scope.batch_id, shot_id=scope.shot_id, purpose=purpose, provider=provider,
                     model=model, attempt=attempt, state="reserved", unit=limits.unit, units=units, started_at=clock.now())
        db.add(row)
        return row, True


def _finish(row: AiCall, state: str, **values) -> None:
    with write() as db:
        base.change(db, AiCall, row.brand_id, row.id, state=state, ended_at=clock.now(), **values)
    log.info("%s %s/%s attempt %s %s: %g %s%s", row.purpose, row.provider, row.model, row.attempt, state, values.get("units", row.units), row.unit,
             f" ({values['error']})" if "error" in values else "")


def call(scope: Scope, purpose: str, provider: str, model: str, units: float, limits: Limits,
         do: Callable[[Job], tuple[dict, int | None]], batch_cap: float | None = None,
         leave: Callable[[Session], float] = lambda db: 0,
         on_retry: Callable[[int, str | None, str | None], None] = lambda attempt, at, error: None, scarce: bool = False) -> dict:
    """Run `do` at most MAX_ATTEMPTS times. `do` returns (result, tokens or None). Units in tokens are an estimate until then.

    `batch_cap` limits the units of this purpose in one batch. `leave` says how many units today are promised to others.
    `scarce` is for video. Once units are spent, there is no other try, so a retry can never use up another shot's clip.
    Its provider saves a job id before it sends, so a row without one was never sent, and we send it now.
    """
    error = "no attempt was made"
    for attempt in range(1, settings.max_attempts + 1):
        key = hashlib.sha256(json.dumps(
            [scope.brand_id, scope.batch_id, scope.run, purpose, scope.target, model, attempt]).encode()).hexdigest()
        try:
            while isinstance(found := _reserve(scope, key, purpose, provider, model, attempt, units, limits, batch_cap, leave),
                             float):
                time.sleep(found)
        except NotRun as e:
            raise CallFailed(str(e)) from e
        row, new = found
        if row.state == "succeeded":
            return row.result
        if not new and row.state == "reserved" and not scarce:  # we died during the call
            _finish(row, "lost", error="stopped before the provider answered")
            error = "the app stopped during the call"
            continue
        if row.state in ("failed", "lost"):
            error = row.error
            if scarce and row.units:
                break
            continue

        retry_after, final = None, scarce
        try:
            result, tokens = do(Job(row))
            real = {"units": tokens} if tokens and limits.unit == "tokens" else {}
            _finish(row, "succeeded", result=result, tokens=tokens, **real)
            on_retry(attempt, None, None)
            return result
        except NotRun as e:
            error, retry_after, final = str(e), e.retry_after, e.final
            _finish(row, "failed", units=0, error=error)
        except httpx.TransportError as e:
            error = f"no answer ({type(e).__name__})"
            _finish(row, "lost", error=error)
        except Exception as e:  # a bad reply or a provider error; either way the units are spent
            error = f"{type(e).__name__}: {e}"[:300]
            _finish(row, "failed", error=error)
        if final:
            break
        if attempt < settings.max_attempts:
            wait = min(MAX_WAIT, retry_after or BACKOFF[attempt - 1] * random.uniform(0.8, 1.2))
            on_retry(attempt + 1, clock.from_now(wait), error)
            time.sleep(wait)
            on_retry(attempt + 1, None, error)
    raise CallFailed(error)


# ---------- What is left ----------

def quota(db: Session) -> Quota:
    """The two scarce allowances: video, and the model that sees pictures."""
    return Quota(providers=[_left(db, integrations.video_model(settings.ai_mode), settings.clip_units),
                            _left(db, integrations.text_model(settings.ai_mode, vision=True))])


def _left(db: Session, p, clip: int | None = None) -> ProviderQuota:
    row = ai_call.usage_since(db, p.model, clock.from_now(-DAY))
    left = max(0, p.limits.per_day - row.booked)
    return ProviderQuota(provider=p.provider, label=p.label, unit=p.limits.unit, limit=p.limits.per_day, used=row.booked - row.reserved,
                         reserved=row.reserved, left=left, clips_left=int(left // clip) if clip else None,
                         resets_at=row.oldest and clock.stamp(datetime.fromisoformat(row.oldest) + timedelta(days=1)))
