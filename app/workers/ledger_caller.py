"""Connects the agents to the ledger. An agent only says what it needs; the ledger handles the budget."""
from typing import Callable

from app.models import Batch, Shot
from app.schemas.ai_call import CallRequest
from app.services import ledger, progress


def make_caller(
    batch: Batch,
    target: str,
    shot_id: int | None = None,
    on_retry: ledger.OnRetry | None = None,
) -> Callable[..., dict]:
    """Return a function that makes AI calls for this batch and target.

    The agents get this function as an argument, so they know nothing about brands, batches or budgets.
    """

    def call(purpose: str, model, units: float, call_provider: ledger.CallProvider) -> dict:
        request = CallRequest(
            brand_id=batch.brand_id,
            batch_id=batch.id,
            run=batch.run,
            target=target,
            shot_id=shot_id,
            purpose=purpose,
            provider=model.provider,
            model=model.model,
            units=units,
            limits=model.limits,
        )
        return ledger.call_with_budget(request, call_provider, on_retry)

    return call


def make_retry_note(shot: Shot, who: str) -> ledger.OnRetry:
    """Return a function that writes each retry on the shot, so the dashboard can show it."""

    def on_retry(attempt: int, retry_at: str | None, error: str | None) -> None:
        note = None
        if error:
            note = f"{who}: {error}"
        progress.update_shot(shot, attempt=attempt, retry_at=retry_at, note=note)

    return on_retry
