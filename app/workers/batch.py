"""Runs a batch, one step after the other:

    planning -> directing -> budgeting -> making -> review

Each step reads what is saved, does its part and saves the result. A step that is already done is
skipped, so after a restart the batch simply runs again and carries on where it stopped.
"""
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app import integrations
from app.agents import budget, director, planner
from app.core import clock
from app.core.exceptions import CallFailed
from app.models import Batch, Product, Reel
from app.services import ledger, progress
from app.services.video_grants import grant_video
from app.workers.facts import get_budget_facts, get_planner_facts, get_product_facts
from app.workers.ledger_caller import make_caller
from app.workers.reel import make_reel

log = logging.getLogger("worker")

REELS_AT_ONCE = 5
AGENT_NAMES = {
    "planning": "planner",
    "directing": "director",
    "budgeting": "budget agent",
}


def run_batch(brand_id: int, batch_id: int) -> None:
    batch = progress.get_row(Batch, brand_id, batch_id)
    try:
        plan_reels(batch)
        write_shots(batch)
        share_video_budget(batch)
        make_reels(batch)
        progress.update_batch(batch, state="review", finished_at=clock.now())
    except CallFailed as error:
        current_state = progress.get_row(Batch, brand_id, batch_id).state
        agent_name = AGENT_NAMES[current_state]
        _fail_batch(batch, f"The {agent_name} did not finish: {error}.")
    except Exception:
        log.exception("batch %s stopped", batch_id)
        _fail_batch(batch, "The app hit an unexpected error. The details are in its log.")


def _fail_batch(batch: Batch, error: str) -> None:
    progress.update_batch(batch, state="failed", finished_at=clock.now(), error=error)


# ---------- Step 1: the planner picks 5 products ----------

def plan_reels(batch: Batch) -> None:
    if progress.get_reels(batch):
        return  # already planned
    progress.update_batch(batch, state="planning")

    products = progress.get_products_for_sale(batch.brand_id)
    facts = [get_planner_facts(product) for product in products]
    picks = planner.pick_products(batch.mode, make_caller(batch, "batch"), facts)
    progress.save_picks(batch, picks)


# ---------- Step 2: the director writes 3 shots for each product ----------

def write_shots(batch: Batch) -> None:
    reels = progress.get_reels_without_shots(batch)
    if not reels:
        return  # already written
    progress.update_batch(batch, state="directing")

    def write_shots_of(reel: Reel) -> str | None:
        return _write_shots_of_reel(batch, reel)

    with ThreadPoolExecutor(REELS_AT_ONCE) as pool:
        errors = list(pool.map(write_shots_of, reels))

    # One failed reel does not stop the others. The batch fails only if no reel has shots
    if not progress.get_first_shots(batch):
        raise CallFailed(errors[0])


def _write_shots_of_reel(batch: Batch, reel: Reel) -> str | None:
    """Save the shots of one reel. Returns the error if the director failed."""
    product = progress.get_row(Product, batch.brand_id, reel.product_id)
    try:
        shots = director.write_reel(
            batch.mode,
            make_caller(batch, f"reel:{reel.id}"),
            get_product_facts(product),
            Path(product.photo_path),
        )
    except CallFailed as error:
        message = f"The director did not finish: {error}. No shots were written."
        progress.update_reel(reel, state="needs_person", error=message)
        return str(error)
    progress.save_shots(reel, shots)
    return None


# ---------- Step 3: the budget agent scores, our code grants the video clips ----------

def share_video_budget(batch: Batch) -> None:
    rows = progress.get_first_shots(batch)
    shots = [shot for shot, _, _ in rows]
    if all(shot.decision for shot in shots):
        return  # already shared
    progress.update_batch(batch, state="budgeting")

    video_model = integrations.video_model(batch.mode)
    units_left = ledger.get_units_left_today(video_model.model, video_model.limits.per_day)
    facts = [get_budget_facts(shot, reel, product) for shot, reel, product in rows]

    decisions = budget.score_shots(batch.mode, make_caller(batch, "batch"), facts, units_left)
    grant_video(shots, decisions, units_left)


# ---------- Step 4: make all reels at the same time ----------

def make_reels(batch: Batch) -> None:
    progress.update_batch(batch, state="making")

    def make(reel: Reel) -> None:
        make_reel(batch, reel)

    with ThreadPoolExecutor(REELS_AT_ONCE) as pool:
        list(pool.map(make, progress.get_unfinished_reels(batch)))  # list() waits for all of them
