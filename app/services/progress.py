"""Everything the workers save on the way. Each function is one short transaction, so a restart carries on after the last one."""
from pathlib import Path
from typing import Sequence

from app.agents.schemas import Decision, Pick, ShotPlan, Verdict
from app.core import clock
from app.core.config import settings
from app.db.session import read, write
from app.models import Batch, Import, Product, Reel, Shot
from app.repositories import base, catalog
from app.repositories import batch as batches
from app.repositories import reel as reels


# ---------- After a restart ----------

def fail_interrupted_imports() -> None:
    with write() as db:
        catalog.fail_running_imports(db, finished_at=clock.now(),
                                     errors=[{"row": 0, "message": "The app restarted during this import. Import again."}])


def unfinished() -> tuple[Sequence[Batch], Sequence[Shot]]:
    """Batches and redos to carry on with."""
    with read() as db:
        return batches.running(db), reels.unfinished_redos(db)


# ---------- An import ----------

def import_loaded(brand_id: int, import_id: int, total: int) -> None:
    with write() as db:
        base.change(db, Import, brand_id, import_id, total=total)


def product_saved(brand_id: int, import_id: int, **values) -> None:
    with write() as db:
        catalog.save_product(db, brand_id, import_id=import_id, **values)
        base.change(db, Import, brand_id, import_id, done=Import.done + 1)


def import_finished(brand_id: int, import_id: int, errors: list[dict]) -> None:
    with write() as db:
        catalog.activate(db, brand_id, import_id)
        base.change(db, Import, brand_id, import_id, state="done", errors=errors, finished_at=clock.now())


def import_failed(brand_id: int, import_id: int, errors: list[dict]) -> None:
    """The brand keeps the catalog it had."""
    with write() as db:
        base.change(db, Import, brand_id, import_id, state="failed", errors=errors, finished_at=clock.now())


# ---------- A batch ----------

def get(model, brand_id: int, row_id: int):
    with read() as db:
        return base.get(db, model, brand_id, row_id)


def set_batch(batch: Batch, **values) -> None:
    with write() as db:
        base.change(db, Batch, batch.brand_id, batch.id, **values)


def reels_of(batch: Batch, *states: str) -> Sequence[Reel]:
    with read() as db:
        return reels.reels(db, batch.brand_id, batch.id, *states)


def products_for_sale(brand_id: int) -> Sequence[Product]:
    with read() as db:
        return catalog.for_sale(db, brand_id)


def picked(batch: Batch, picks: list[Pick]) -> None:
    with write() as db:
        db.add_all(Reel(brand_id=batch.brand_id, batch_id=batch.id, **p.model_dump()) for p in picks)


def reels_to_direct(batch: Batch) -> Sequence[Reel]:
    with read() as db:
        return reels.without_shots(db, batch.brand_id, batch.id)


def directed(reel: Reel, plans: list[ShotPlan]) -> None:
    with write() as db:
        db.add_all(Shot(brand_id=reel.brand_id, reel_id=reel.id, position=i, **p.model_dump()) for i, p in enumerate(plans, 1))


def shots_to_budget(batch: Batch) -> Sequence[tuple[Shot, Reel, Product]]:
    with read() as db:
        return reels.first_shots(db, batch.brand_id, batch.id)


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def grant(brand_id: int, decisions: list[Decision], order: dict[int, int], units_left: float) -> None:
    """The agent scored and asked. This code spends: best score first, until a limit is reached. `order` settles a tie."""
    asked = sorted((d for d in decisions if d.want == "video"), key=lambda d: (d.drift_risk - d.motion_value, order[d.shot_id]))
    limit = min(settings.video_shots_per_batch, int(units_left // settings.clip_units))
    with write() as db:
        for d in decisions:
            decision, reason = "cheap", d.reason
            if d.want == "video":
                place = asked.index(d) + 1
                if d.motion_value <= d.drift_risk:
                    reason = f"Asked for video, but the risk of changing the product is not worth it. {d.reason}"
                elif place <= limit:
                    decision, reason = "video", f"Ranked {_ordinal(place)} of {len(asked)} that asked for video. {d.reason}"
                elif limit < settings.video_shots_per_batch:
                    reason = f"Ranked {_ordinal(place)}, but today's free video clips left: {limit}. {d.reason}"
                else:
                    reason = f"Ranked {_ordinal(place)}; the limit is {limit} video shots. {d.reason}"
            base.change(db, Shot, brand_id, d.shot_id, motion_value=d.motion_value, drift_risk=d.drift_risk, want=d.want, decision=decision,
                        decision_reason=reason)


# ---------- A reel ----------

def set_reel(reel: Reel, **values) -> None:
    with write() as db:
        base.change(db, Reel, reel.brand_id, reel.id, **values)


def latest_shots(reel: Reel) -> Sequence[Shot]:
    with read() as db:
        return reels.latest_shots(db, reel.brand_id, reel.id)


def reel_stopped(reel: Reel, error: str) -> None:
    with write() as db:
        reels.give_up_unfinished(db, reel.brand_id, reel.id)
        base.change(db, Reel, reel.brand_id, reel.id, state="needs_person", error=error)


# ---------- A shot ----------

def set_shot(shot: Shot, **values) -> None:
    with write() as db:
        base.change(db, Shot, shot.brand_id, shot.id, **values)


def shot_version(shot: Shot, version: int) -> Shot:
    with read() as db:
        return reels.shot_version(db, shot.brand_id, shot.reel_id, shot.position, version)


def judged(shot: Shot, verdict: Verdict | None, problem: str | None, frames: list[Path]) -> None:
    """The critic's answer and what follows from it, saved together: done, one more try, or a person. No answer is never a pass."""
    first = shot.clip_no == 1
    if verdict and verdict.passed:
        after = dict(state="done", note=shot.note if first else "The critic failed the first clip and passed this one.")
    elif verdict and first:
        after = dict(state="rendering", clip_no=2, clip_path=None, note="Redoing once: the critic did not pass the first clip.")
    else:
        after = dict(state="needs_person", note="The critic did not pass this clip twice." if verdict else "The critic could not check this clip.")
    answer = verdict.model_dump() if verdict else dict(verdict=None, shape_ok=None, colour_ok=None, logo_text_ok=None, added_objects=[], issue=problem)
    with write() as db:
        reels.add_critic_result(db, shot.brand_id, shot_id=shot.id, attempt=shot.clip_no, clip_kind=shot.decision, frames=[str(f) for f in frames],
                                checked_at=clock.now(), **answer)
        base.change(db, Shot, shot.brand_id, shot.id, attempt=1, retry_at=None, **after)
