"""Starts background work, each piece in its own thread, and carries on with what a restart cut off."""
import logging
import threading

from app.services import progress
from app.workers.batch import run_batch
from app.workers.catalog import run_import
from app.workers.reel import run_redo

log = logging.getLogger("worker")


def _start_thread(function, *args) -> None:
    # daemon: the app can stop without waiting for the thread. The work is saved step by step
    thread = threading.Thread(target=function, args=args, daemon=True)
    thread.start()


def start_import(brand_id: int, import_id: int, load_products) -> None:
    _start_thread(run_import, brand_id, import_id, load_products)


def start_batch(brand_id: int, batch_id: int) -> None:
    _start_thread(run_batch, brand_id, batch_id)


def start_redo(brand_id: int, shot_id: int) -> None:
    _start_thread(run_redo, brand_id, shot_id)


def resume_unfinished_work() -> None:
    """Called once, when the app starts."""
    progress.fail_interrupted_imports()
    # Read both lists before starting anything, so that nothing is started twice
    batches = progress.get_running_batches()
    redos = progress.get_unfinished_redos()

    for batch in batches:
        log.info("resuming batch %s", batch.id)
        start_batch(batch.brand_id, batch.id)
    for shot in redos:
        start_redo(shot.brand_id, shot.id)
