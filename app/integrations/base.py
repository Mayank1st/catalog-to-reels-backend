"""What the outside services share: how their limits are written, and how a refusal is read."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

import httpx

from app.core.exceptions import NotRun

MAX_WAIT = 60  # seconds; the longest we wait before trying again


@dataclass
class Limits:
    """How much of a service we may use. None means no limit."""

    unit: str  # for example "tokens"
    per_day: float | None = None
    per_minute: float | None = None
    usage_is_exact: bool = True  # False: the service counts more than its usage numbers say


@dataclass
class LocalModel:
    """A model that runs on this computer. It is free, but its runs are logged like all others."""

    model: str
    provider: str = "local"
    limits: Limits = field(default_factory=lambda: Limits("runs"))


class Job(Protocol):
    """What a slow service saves on the way, so that a restart can collect the result.

    services/ledger.py has the real class. This only describes it, because integrations must not
    import services.
    """

    row_id: int
    id: str | None
    url: str | None
    started_at: datetime

    def save_job_id(self, job_id: str) -> None: ...

    def save_result_url(self, url: str) -> None: ...


def check_response(response: httpx.Response) -> None:
    """Raise NotRun if the service refused before doing any work. Other errors raise as they are,
    and their units stay spent."""
    status = response.status_code

    if status == 429:
        wait = _read_retry_after(response)
        is_day_limit = wait > MAX_WAIT  # so long a wait means that the day's limit is used up
        reason = "429 too many requests"
        if is_day_limit:
            reason = "today's free limit is used up"
        raise NotRun(reason, retry_after=wait, final=is_day_limit)
    if status in (400, 401, 403, 404, 413):
        raise NotRun(f"refused with HTTP {status}", final=True)
    if status == 503:
        raise NotRun("service unavailable (503)")
    response.raise_for_status()


def _read_retry_after(response: httpx.Response) -> float:
    """How many seconds the service asks us to wait."""
    try:
        return float(response.headers["retry-after"])
    except (KeyError, ValueError):
        return 30  # it did not say. The limit is per minute, so two such waits are enough
