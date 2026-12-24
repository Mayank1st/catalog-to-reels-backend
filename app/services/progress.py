"""Everything the workers read and save on the way.

Each function is one short transaction, so after a restart the work carries on from the last one.
"""
from pathlib import Path
from typing import Sequence

from app.agents.schemas import Pick, ShotPlan, Verdict
from app.core import clock
from app.db.session import read, write
from app.models import Batch, Import, Product, Reel, Shot
from app.repositories import base as base_repository
from app.repositories import batch as batch_repository
from app.repositories import catalog as catalog_repository
from app.repositories import reel as reel_repository
from app.schemas.catalog import RowError


# ---------- After a restart ----------

def fail_interrupted_imports() -> None:
    error = RowError(row=0, message="The app restarted during this import. Import again.")
    with write() as db:
        catalog_repository.fail_running_imports_of_all_brands(
            db, errors=[error.model_dump()], finished_at=clock.now()
        )


def get_running_batches() -> Sequence[Batch]:
    with read() as db:
        return batch_repository.get_running_batches_of_all_brands(db)


def get_unfinished_redos() -> Sequence[Shot]:
    with read() as db:
        return reel_repository.get_unfinished_redos_of_all_brands(db)


# ---------- An import ----------

def save_import_total(brand_id: int, import_id: int, total: int) -> None:
    with write() as db:
        base_repository.update_row(db, Import, brand_id, import_id, total=total)


def save_product(brand_id: int, import_id: int, **values) -> None:
    with write() as db:
        catalog_repository.save_product(db, brand_id, import_id=import_id, **values)
        # `Import.done + 1` is counted by the database, because six threads save products at once
        base_repository.update_row(db, Import, brand_id, import_id, done=Import.done + 1)


def finish_import(brand_id: int, import_id: int, errors: list[RowError]) -> None:
    """The new catalog replaces the old one."""
    with write() as db:
        catalog_repository.activate_products_of_import(db, brand_id, import_id)
        base_repository.update_row(
            db,
            Import,
            brand_id,
            import_id,
            state="done",
            errors=[error.model_dump() for error in errors],
            finished_at=clock.now(),
        )


def fail_import(brand_id: int, import_id: int, errors: list[RowError]) -> None:
    """The brand keeps the catalog it had."""
    with write() as db:
        base_repository.update_row(
            db,
            Import,
            brand_id,
            import_id,
            state="failed",
            errors=[error.model_dump() for error in errors],
            finished_at=clock.now(),
        )


# ---------- A batch ----------

def get_row(model, brand_id: int, row_id: int):
    with read() as db:
        return base_repository.get_row(db, model, brand_id, row_id)


def update_batch(batch: Batch, **values) -> None:
    with write() as db:
        base_repository.update_row(db, Batch, batch.brand_id, batch.id, **values)


def get_reels(batch: Batch) -> Sequence[Reel]:
    with read() as db:
        return reel_repository.get_reels(db, batch.brand_id, batch.id)


def get_unfinished_reels(batch: Batch) -> Sequence[Reel]:
    states = ["queued", "making", "assembling"]
    with read() as db:
        return reel_repository.get_reels_in_states(db, batch.brand_id, batch.id, states)


def get_products_for_sale(brand_id: int) -> Sequence[Product]:
    with read() as db:
        return catalog_repository.get_products_for_sale(db, brand_id)


def save_picks(batch: Batch, picks: list[Pick]) -> None:
    """One new reel for each product the planner picked."""
    with write() as db:
        for pick in picks:
            reel = Reel(
                brand_id=batch.brand_id,
                batch_id=batch.id,
                product_id=pick.product_id,
                rank=pick.rank,
                reason=pick.reason,
            )
            db.add(reel)


def get_reels_without_shots(batch: Batch) -> Sequence[Reel]:
    with read() as db:
        return reel_repository.get_reels_without_shots(db, batch.brand_id, batch.id)


def save_shots(reel: Reel, plans: list[ShotPlan]) -> None:
    """The three shots the director wrote."""
    with write() as db:
        for position, plan in enumerate(plans, start=1):
            shot = Shot(
                brand_id=reel.brand_id,
                reel_id=reel.id,
                position=position,
                **plan.model_dump(),
            )
            db.add(shot)


def get_first_shots(batch: Batch) -> Sequence[tuple[Shot, Reel, Product]]:
    with read() as db:
        return reel_repository.get_first_shots(db, batch.brand_id, batch.id)


# ---------- A reel ----------

def update_reel(reel: Reel, **values) -> None:
    with write() as db:
        base_repository.update_row(db, Reel, reel.brand_id, reel.id, **values)


def get_latest_shots(reel: Reel) -> Sequence[Shot]:
    with read() as db:
        return reel_repository.get_latest_shots(db, reel.brand_id, reel.id)


def stop_reel(reel: Reel, error: str) -> None:
    """The reel could not be made. Its unfinished shots, and the reel itself, now need a person."""
    with write() as db:
        reel_repository.mark_unfinished_shots(db, reel.brand_id, reel.id)
        base_repository.update_row(
            db, Reel, reel.brand_id, reel.id, state="needs_person", error=error
        )


# ---------- A shot ----------

def update_shot(shot: Shot, **values) -> None:
    with write() as db:
        base_repository.update_row(db, Shot, shot.brand_id, shot.id, **values)


def get_previous_version(shot: Shot) -> Shot:
    with read() as db:
        return reel_repository.get_shot_version(
            db, shot.brand_id, shot.reel_id, shot.position, shot.version - 1
        )


def save_verdict(
    shot: Shot, verdict: Verdict | None, problem: str | None, frames: list[Path]
) -> None:
    """Save the critic's answer and what happens next, together.

    `verdict` is None when the critic did not answer; `problem` then says why.
    """
    if verdict is not None:
        # The counts only help the model to look closely. They are in the ledger's log, not here
        answer = verdict.model_dump(exclude={"items_in_photo", "items_in_frames"})
    else:
        answer = {
            "verdict": None,
            "shape_ok": None,
            "colour_ok": None,
            "logo_text_ok": None,
            "added_objects": [],
            "issue": problem,
        }

    with write() as db:
        reel_repository.add_critic_result(
            db,
            shot.brand_id,
            shot_id=shot.id,
            attempt=shot.clip_no,
            clip_kind=shot.decision,
            frames=[str(frame) for frame in frames],
            checked_at=clock.now(),
            **answer,
        )
        next_step = _get_next_step(shot, verdict)
        base_repository.update_row(
            db, Shot, shot.brand_id, shot.id, attempt=1, retry_at=None, **next_step
        )


def _get_next_step(shot: Shot, verdict: Verdict | None) -> dict:
    """The shot is done, or gets one more clip, or needs a person. No answer never counts as a pass."""
    is_first_clip = shot.clip_no == 1

    if verdict is None:
        return {"state": "needs_person", "note": "The critic could not check this clip."}

    if verdict.passed:
        if is_first_clip:
            # The retry messages of this check have overwritten the note, so put back what it said
            return {"state": "done", "note": shot.note}
        return {
            "state": "done",
            "note": "The critic failed the first clip and passed this one.",
        }

    if is_first_clip:
        return {
            "state": "rendering",
            "clip_no": 2,
            "clip_path": None,  # no clip path means: make a clip
            "note": "Redoing once: the critic did not pass the first clip.",
        }

    return {"state": "needs_person", "note": "The critic did not pass this clip twice."}
