"""Starting, retrying and showing a batch. workers/batch.py does the work."""
from sqlalchemy.orm import Session

from app.core import clock, security
from app.core.config import settings
from app.core.exceptions import Conflict, Invalid, NotFound
from app.db.session import write
from app.models import Batch
from app.repositories import base as base_repository
from app.repositories import batch as batch_repository
from app.repositories import catalog as catalog_repository
from app.repositories import reel as reel_repository
from app.schemas.batch import (
    BatchResponse,
    RetryBatchResponse,
    RunTokenResponse,
    StartBatchResponse,
)
from app.services.batch_response import build_batch_response
from app.workers import runner

REELS_PER_BATCH = 5


def create_run_token(brand_id: int) -> RunTokenResponse:
    return RunTokenResponse(run_token=security.create_run_token(brand_id))


def start_batch(brand_id: int, run_token: str) -> StartBatchResponse:
    """Start a batch, or give back the one that this token already started.

    All checks and the insert are in one write transaction. If the button is pressed five times at once,
    the first request saves the batch and the other four find it.
    """
    if not security.is_run_token_valid(run_token, brand_id):
        raise Invalid("Open the start form again")

    with write() as db:
        existing_batch = batch_repository.get_by_run_token(db, brand_id, run_token)
        if existing_batch is not None:
            return StartBatchResponse(batch_id=str(existing_batch.id), created=False)

        _check_batch_can_start(db, brand_id)
        batch = Batch(
            brand_id=brand_id,
            idem_key=run_token,
            mode=settings.ai_mode,
            state="planning",
            started_at=clock.now(),
        )
        db.add(batch)

    runner.start_batch(brand_id, batch.id)
    return StartBatchResponse(batch_id=str(batch.id), created=True)


def _check_batch_can_start(db: Session, brand_id: int) -> None:
    if batch_repository.has_running_batch(db, brand_id):
        raise Conflict("A batch is already running")
    if catalog_repository.has_running_import(db, brand_id):
        raise Conflict("Wait for the import to finish")
    if catalog_repository.count_photos_for_sale(db, brand_id) < REELS_PER_BATCH:
        raise Invalid("A batch needs at least 5 available products with different photos")


def retry_batch(brand_id: int, batch_id: int) -> RetryBatchResponse:
    """Run a failed batch again. Steps that were finished are not done twice."""
    with write() as db:
        batch = base_repository.get_row(db, Batch, brand_id, batch_id)
        if batch is None:
            raise NotFound()
        if batch.state != "failed":
            raise Conflict("Only a failed batch can be retried")
        if batch_repository.has_running_batch(db, brand_id):
            raise Conflict("A batch is already running")

        # A higher run number gives the AI calls new duplicate keys, so they may be tried again
        base_repository.update_row(
            db,
            Batch,
            brand_id,
            batch_id,
            state="planning",
            run=batch.run + 1,
            error=None,
            finished_at=None,
        )
        reel_repository.queue_unfinished_reels(db, brand_id, batch_id)

    runner.start_batch(brand_id, batch_id)
    return RetryBatchResponse()


def get_batch(db: Session, brand_id: int, batch_id: str) -> BatchResponse:
    """`batch_id` is a number, or the word "latest"."""
    if batch_id == "latest":
        batch = batch_repository.get_latest(db, brand_id)
        if batch is None:
            raise NotFound("No batch yet")
        return build_batch_response(db, batch)

    if not batch_id.isdecimal():
        raise NotFound()
    batch = base_repository.get_row(db, Batch, brand_id, int(batch_id))
    if batch is None:
        raise NotFound()
    return build_batch_response(db, batch)
