"""What the outside services share: how their limits are written, and how a refusal is read."""
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import httpx

from app.core.exceptions import NotRun

MAX_WAIT = 60  # seconds; the longest we wait before trying again


@dataclass
class Limits:
    unit: str
    per_day: float | None = None
    per_minute: float | None = None


class Job(Protocol):
    """What a slow service saves on the way, so that a restart can collect the result. The ledger provides it."""
    id: str | None
    url: str | None
    started_at: datetime

    def submitted(self, job_id: str) -> None: ...

    def finished_at_url(self, url: str) -> None: ...


def check(r: httpx.Response) -> None:
    """Turn a refusal into NotRun. Other errors raise as they are, with their units kept."""
    if r.status_code == 429:
        try:
            wait = float(r.headers["retry-after"])
        except (KeyError, ValueError):
            wait = 30  # the limit is per minute, so two waits outlast it
        raise NotRun("429 too many requests", wait, final=wait > MAX_WAIT)  # a longer wait means the day's limit
    if r.status_code in (400, 401, 403, 404, 413):
        raise NotRun(f"refused with HTTP {r.status_code}", final=True)
    if r.status_code == 503:
        raise NotRun("service unavailable (503)")
    r.raise_for_status()
