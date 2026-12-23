"""Makes one reel: its three shots at once, then the final edit. Also redoes one shot after a person's comment."""
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.agents import director
from app.core.config import settings
from app.core.money import money
from app.media import assemble, music
from app.models import Batch, Product, Reel, Shot
from app.services import progress
from app.workers.shot import caller, make_shot, product_facts, retry_note, stage_of

log = logging.getLogger("worker")


def make_reel(batch: Batch, reel: Reel) -> None:
    progress.set_reel(reel, state="making")
    try:
        product = progress.get(Product, batch.brand_id, reel.product_id)
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda shot: make_shot(batch, product, shot), progress.latest_shots(reel)))
        progress.set_reel(reel, state="assembling")
        put_together(batch, reel, product)
    except Exception as e:
        log.exception("reel %s stopped", reel.id)
        progress.reel_stopped(reel, f"This reel was not put together: {e}")


def put_together(batch: Batch, reel: Reel, product: Product) -> None:
    """Join the three latest clips. Also done when a shot needs a person, so there is something to watch."""
    shots = progress.latest_shots(reel)
    version = reel.file_version + 1
    out = settings.data_dir / "reels" / str(reel.id) / f"v{version}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    label = lambda s: None if batch.mode == "live" else "FAKE CLIP, NOT AI VIDEO" if s.decision == "video" else "FAKE AI MODE"
    assemble.assemble([{"role": s.role, "seconds": s.seconds, "on_screen_text": s.on_screen_text, "stage": stage_of(reel, product, s), "clip": s.clip_path,
                        "voice": s.voice_path, "words": s.words, "label": label(s)} for s in shots],
                      money(product.currency, product.price), music.bed(), out)
    person = any(s.state == "needs_person" for s in shots)
    progress.set_reel(reel, file_path=str(out), file_version=version, redoing=False, error=None, state="needs_person" if person else "ready")


def run_redo(brand_id: int, shot_id: int) -> None:
    """Make one new version of one shot, then join it with the other two clips, which are not touched."""
    shot = progress.get(Shot, brand_id, shot_id)
    reel = progress.get(Reel, brand_id, shot.reel_id)
    batch = progress.get(Batch, brand_id, reel.batch_id)
    old = progress.shot_version(shot, shot.version - 1)
    part = lambda *names: {n: getattr(old, n) for n in names}
    try:
        product = progress.get(Product, brand_id, reel.product_id)
        plan = part("role", "on_screen_text", "voice_over", "motion_prompt", "cheap_motion", "seconds")
        new = director.redirect(batch.mode, caller(batch, f"shot:{shot_id}", shot_id, on_retry=retry_note(shot, "Director")), product_facts(product),
                                Path(product.photo_path), plan, shot.comment)
        if not shot.voice_path:  # after a restart, keep what was already made
            progress.set_shot(shot, **new.model_dump())
        make_shot(batch, product, shot)
        put_together(batch, reel, product)
    except Exception as e:
        log.exception("redo of shot %s stopped", shot_id)
        kept = part("seconds", "on_screen_text", "voice_over", "motion_prompt", "cheap_motion", "decision", "decision_reason", "state", "clip_path",
                    "voice_path", "words")
        progress.set_shot(shot, **kept, attempt=1, retry_at=None, note=f"The redo did not work ({e}). The earlier clip was kept.")
        progress.set_reel(reel, redoing=False)
