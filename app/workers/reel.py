"""Makes one reel: its three shots at once, then the final edit. Also redoes one shot after a comment."""
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.agents import director
from app.core.config import settings
from app.core.money import money
from app.media import assemble, music
from app.models import Batch, Product, Reel, Shot
from app.services import progress
from app.workers.facts import get_product_facts
from app.workers.ledger_caller import make_caller, make_retry_note
from app.workers.shot import make_shot, make_stage

log = logging.getLogger("worker")

SHOTS_AT_ONCE = 3


def make_reel(batch: Batch, reel: Reel) -> None:
    progress.update_reel(reel, state="making")
    try:
        product = progress.get_row(Product, batch.brand_id, reel.product_id)

        def make(shot: Shot) -> None:
            make_shot(batch, product, shot)

        with ThreadPoolExecutor(SHOTS_AT_ONCE) as pool:
            list(pool.map(make, progress.get_latest_shots(reel)))  # list() waits for all of them

        progress.update_reel(reel, state="assembling")
        edit_reel(batch, reel, product)
    except Exception as error:
        log.exception("reel %s stopped", reel.id)
        progress.stop_reel(reel, f"This reel was not put together: {error}")


def edit_reel(batch: Batch, reel: Reel, product: Product) -> None:
    """Join the three latest clips into one video.

    Also done when a shot needs a person, so that there is something to watch.
    """
    shots = progress.get_latest_shots(reel)
    version = reel.file_version + 1
    video_path = settings.data_dir / "reels" / str(reel.id) / f"v{version}.mp4"
    video_path.parent.mkdir(parents=True, exist_ok=True)

    reel_shots = []
    for shot in shots:
        reel_shot = assemble.ReelShot(
            role=shot.role,
            seconds=shot.seconds,
            on_screen_text=shot.on_screen_text,
            stage=make_stage(reel, product, shot),
            clip_path=shot.clip_path,
            voice_path=shot.voice_path,
            words=shot.words,
            label=_get_fake_label(batch, shot),
        )
        reel_shots.append(reel_shot)
    price = money(product.currency, product.price)
    assemble.assemble_reel(reel_shots, price, music.get_music(), video_path)

    state = "ready"
    if any(shot.state == "needs_person" for shot in shots):
        state = "needs_person"
    progress.update_reel(
        reel,
        file_path=str(video_path),
        file_version=version,
        redoing=False,
        error=None,
        state=state,
    )


def _get_fake_label(batch: Batch, shot: Shot) -> str | None:
    """In fake mode, a warning is written on the video itself."""
    if batch.mode == "live":
        return None
    if shot.decision == "video":
        return "FAKE CLIP, NOT AI VIDEO"
    return "FAKE AI MODE"


# ---------- Redo one shot ----------

def run_redo(brand_id: int, shot_id: int) -> None:
    """Make a new version of one shot, then join it with the other two clips, which are not touched."""
    shot = progress.get_row(Shot, brand_id, shot_id)
    reel = progress.get_row(Reel, brand_id, shot.reel_id)
    batch = progress.get_row(Batch, brand_id, reel.batch_id)
    previous_shot = progress.get_previous_version(shot)

    try:
        product = progress.get_row(Product, brand_id, reel.product_id)
        _rewrite_shot(batch, product, shot, previous_shot)
        make_shot(batch, product, shot)
        edit_reel(batch, reel, product)
    except Exception as error:
        log.exception("redo of shot %s stopped", shot_id)
        _restore_previous_shot(shot, previous_shot, error)
        progress.update_reel(reel, redoing=False)


def _rewrite_shot(batch: Batch, product: Product, shot: Shot, previous_shot: Shot) -> None:
    """The director changes the shot to follow the person's comment."""
    old_plan = {
        "role": previous_shot.role,
        "on_screen_text": previous_shot.on_screen_text,
        "voice_over": previous_shot.voice_over,
        "motion_prompt": previous_shot.motion_prompt,
        "cheap_motion": previous_shot.cheap_motion,
        "seconds": previous_shot.seconds,
    }
    call = make_caller(
        batch, f"shot:{shot.id}", shot.id, on_retry=make_retry_note(shot, "Director")
    )
    new_plan = director.rewrite_shot(
        batch.mode,
        call,
        get_product_facts(product),
        Path(product.photo_path),
        old_plan,
        shot.comment,
    )
    if shot.voice_path is None:  # after a restart, the shot may have its new plan and voice already
        progress.update_shot(shot, **new_plan.model_dump())


def _restore_previous_shot(shot: Shot, previous_shot: Shot, error: Exception) -> None:
    """The redo failed, so the new version gets everything the earlier one had."""
    progress.update_shot(
        shot,
        seconds=previous_shot.seconds,
        on_screen_text=previous_shot.on_screen_text,
        voice_over=previous_shot.voice_over,
        motion_prompt=previous_shot.motion_prompt,
        cheap_motion=previous_shot.cheap_motion,
        decision=previous_shot.decision,
        decision_reason=previous_shot.decision_reason,
        state=previous_shot.state,
        clip_path=previous_shot.clip_path,
        voice_path=previous_shot.voice_path,
        words=previous_shot.words,
        attempt=1,
        retry_at=None,
        note=f"The redo did not work ({error}). The earlier clip was kept.",
    )
