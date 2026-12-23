"""Runs a batch. Each step reads what is saved, does its part and saves, so a restart carries on from there.

planning -> directing -> budgeting -> making -> review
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
from app.workers.reel import make_reel
from app.workers.shot import caller, product_facts

log = logging.getLogger("worker")
STEPS = {"planning": "planner", "directing": "director", "budgeting": "budget agent"}


def run_batch(brand_id: int, batch_id: int) -> None:
    batch = progress.get(Batch, brand_id, batch_id)
    try:
        plan(batch)
        direct(batch)
        share_budget(batch)
        progress.set_batch(batch, state="making")
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(lambda reel: make_reel(batch, reel), progress.reels_of(batch, "queued", "making", "assembling")))
        progress.set_batch(batch, state="review", finished_at=clock.now())
    except CallFailed as e:
        step = STEPS[progress.get(Batch, brand_id, batch_id).state]
        progress.set_batch(batch, state="failed", finished_at=clock.now(), error=f"The {step} did not finish: {e}.")
    except Exception:
        log.exception("batch %s stopped", batch_id)
        progress.set_batch(batch, state="failed", finished_at=clock.now(), error="The app hit an unexpected error. The details are in its log.")


def plan(batch: Batch) -> None:
    if progress.reels_of(batch):
        return
    progress.set_batch(batch, state="planning")
    facts = [{"product_id": p.id, **product_facts(p), "published_at": p.published_at, "photo": p.photo_hash,
              "photo_size": p.photo_size, "clean_cutout": not p.cutout_path.endswith(".card.png")} for p in progress.products_for_sale(batch.brand_id)]
    progress.picked(batch, planner.plan(batch.mode, caller(batch, "batch"), facts))


def direct(batch: Batch) -> None:
    todo = progress.reels_to_direct(batch)
    if not todo:
        return
    progress.set_batch(batch, state="directing")

    def one(reel: Reel) -> str | None:
        product = progress.get(Product, batch.brand_id, reel.product_id)
        try:
            shots = director.direct(batch.mode, caller(batch, f"reel:{reel.id}"), product_facts(product), Path(product.photo_path))
        except CallFailed as e:
            progress.set_reel(reel, state="needs_person", error=f"The director did not finish: {e}. No shots were written.")
            return str(e)
        progress.directed(reel, shots)

    with ThreadPoolExecutor(5) as pool:
        errors = list(pool.map(one, todo))
    if not progress.shots_to_budget(batch):
        raise CallFailed(errors[0])


def share_budget(batch: Batch) -> None:
    rows = progress.shots_to_budget(batch)
    if all(shot.decision for shot, _, _ in rows):
        return
    progress.set_batch(batch, state="budgeting")
    left = ledger.units_left(integrations.video_model(batch.mode))
    facts = [{"shot_id": s.id, "product_rank": reel.rank, "product": p.title, "description": p.description[:200], "tags": p.tags[:200],
              "role": s.role, "on_screen_text": s.on_screen_text, "motion_prompt": s.motion_prompt, "cheap_motion": s.cheap_motion} for s, reel, p in rows]
    decisions = budget.score(batch.mode, caller(batch, "batch"), facts, left)
    progress.grant(batch.brand_id, decisions, {s.id: i for i, (s, _, _) in enumerate(rows)}, left)
