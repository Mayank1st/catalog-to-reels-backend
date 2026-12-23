"""Starts background work, each piece in its own thread, and carries on with what a restart cut off."""
import logging
import threading

from app.services import progress
from app.workers.batch import run_batch
from app.workers.catalog import run_import
from app.workers.reel import run_redo

log = logging.getLogger("worker")


def _start(target, *args) -> None:
    threading.Thread(target=target, args=args, daemon=True).start()


def start_import(brand_id: int, import_id: int, load) -> None:
    _start(run_import, brand_id, import_id, load)


def start_batch(brand_id: int, batch_id: int) -> None:
    _start(run_batch, brand_id, batch_id)


def start_redo(brand_id: int, shot_id: int) -> None:
    _start(run_redo, brand_id, shot_id)


def resume() -> None:
    """Called once when the app starts."""
    progress.fail_interrupted_imports()
    batches, redos = progress.unfinished()
    for batch in batches:
        log.info("resuming batch %s", batch.id)
        start_batch(batch.brand_id, batch.id)
    for shot in redos:
        start_redo(shot.brand_id, shot.id)
