"""One product to one finished reel, without the web app.

    python scripts/one_reel.py          uses AI_MODE from .env (fake by default)

Uses at most 1 video clip, and none if check_providers.py has already made one. It counts against
the app's own daily limit.
"""
import shutil
import sys

from common import CLIP, PHOTO, PRODUCT, get_script_brand_id, now, settings, write
from sqlalchemy import func, select

# Must be set before the agents are imported, because the budget agent's prompt names this limit
settings.video_shots_per_batch = 1
settings.video_redos_per_batch = 0

from app.db.session import read  # noqa: E402
from app.media import cutout  # noqa: E402
from app.models import AiCall, Batch, Product, Reel  # noqa: E402
from app.services import progress  # noqa: E402
from app.workers.batch import run_batch, write_shots  # noqa: E402


def create_batch(brand_id: int) -> tuple[Batch, Reel]:
    """A batch with one picked product, so the planner is not needed."""
    photo = settings.data_dir / "photos" / "one-reel.jpg"
    photo.parent.mkdir(exist_ok=True)
    shutil.copy(PHOTO, photo)
    cutout_path = cutout.cut_out(photo)
    if cutout_path is None:
        cutout_path = cutout.card(photo)

    with write() as db:
        number = db.scalar(select(func.count(Batch.id))) + 1
        product = Product(
            **PRODUCT,
            brand_id=brand_id,
            source_id=f"one-reel-{number}",
            published_at="2023-02-03",
            available=True,
            photo_path=str(photo),
            photo_hash="fixture",
            photo_size="1400x1400",
            cutout_path=str(cutout_path),
            import_id=0,
        )
        batch = Batch(
            brand_id=brand_id,
            idem_key=f"one-{number}",
            mode=settings.ai_mode,
            state="directing",
            started_at=now(),
        )
        db.add_all([product, batch])
        db.flush()  # gives both an id
        reel = Reel(
            brand_id=brand_id, batch_id=batch.id, product_id=product.id, rank=1, reason="fixture"
        )
        db.add(reel)
    return batch, reel


def use_saved_clip(batch: Batch, reel: Reel) -> None:
    """Give the hero shot the clip that check_providers.py made."""
    write_shots(batch)
    for shot in progress.get_latest_shots(reel):
        if shot.role == "hero":
            progress.update_shot(
                shot,
                decision="video",
                decision_reason="Reuses the clip made by check_providers.py.",
                clip_path=str(CLIP),
            )
        else:
            progress.update_shot(
                shot, decision="cheap", decision_reason="One clip only, and the hero has it."
            )
    print(f"Reusing {CLIP}, so no video clip is spent.")


def print_calls(batch: Batch) -> None:
    with read() as db:
        query = select(AiCall).where(AiCall.batch_id == batch.id).order_by(AiCall.id)
        for call in db.scalars(query):
            print(f"{call.purpose}: {call.provider}, {call.state}, {call.units:g} {call.unit}")


def main() -> int:
    brand_id = get_script_brand_id()
    batch, reel = create_batch(brand_id)
    if settings.ai_mode == "live" and CLIP.exists():
        use_saved_clip(batch, reel)
    run_batch(brand_id, batch.id)

    finished_reel = progress.get_row(Reel, brand_id, reel.id)
    print(f"mode={settings.ai_mode} state={finished_reel.state} error={finished_reel.error}")
    print(f"file={finished_reel.file_path}")
    print_calls(batch)
    return 0 if finished_reel.file_path else 1


sys.exit(main())
