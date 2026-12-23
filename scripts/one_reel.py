"""One product to one finished reel, without the web app: director, three clips, critic, voice, captions, music.

    python scripts/one_reel.py          uses AI_MODE from .env (fake by default)

Uses at most 1 video clip, and none if check_providers.py has already made one. It counts against the app's own daily limit.
"""
import shutil
import sys

from common import CLIP, PHOTO, PRODUCT, now, script_brand, settings, write

settings.video_shots_per_batch, settings.video_redos_per_batch = 1, 0  # before the budget agent's rules are read
from sqlalchemy import func, select  # noqa: E402

from app.db.session import read  # noqa: E402
from app.media import cutout  # noqa: E402
from app.models import AiCall, Batch, Product, Reel  # noqa: E402
from app.services import progress  # noqa: E402
from app.workers.batch import direct, run_batch  # noqa: E402

brand = script_brand()
photo = settings.data_dir / "photos" / "one-reel.jpg"
photo.parent.mkdir(exist_ok=True)
shutil.copy(PHOTO, photo)
cut = cutout.cut_out(photo) or cutout.card(photo)
with write() as db:
    n = db.scalar(select(func.count(Batch.id))) + 1
    product = Product(**PRODUCT, brand_id=brand, source_id=f"one-reel-{n}", published_at="2023-02-03", available=True, photo_path=str(photo),
                      photo_hash="fixture", photo_size="1400x1400", cutout_path=str(cut), import_id=0)
    batch = Batch(brand_id=brand, idem_key=f"one-{n}", mode=settings.ai_mode, state="directing", started_at=now())
    db.add_all([product, batch])
    db.flush()
    reel = Reel(brand_id=brand, batch_id=batch.id, product_id=product.id, rank=1, reason="fixture")
    db.add(reel)
if settings.ai_mode == "live" and CLIP.exists():
    direct(batch)
    for shot in progress.latest_shots(reel):
        if shot.role == "hero":
            progress.set_shot(shot, decision="video", decision_reason="Reuses the clip made by check_providers.py.", clip_path=str(CLIP))
        else:
            progress.set_shot(shot, decision="cheap", decision_reason="One clip only, and the hero has it.")
    print(f"Reusing {CLIP}, so no video clip is spent.")
run_batch(brand, batch.id)
done = progress.get(Reel, brand, reel.id)
print(f"mode={settings.ai_mode} state={done.state} error={done.error}\nfile={done.file_path}")
with read() as db:
    for c in db.scalars(select(AiCall).where(AiCall.batch_id == batch.id).order_by(AiCall.id)):
        print({name: getattr(c, name) for name in ("purpose", "provider", "state", "units", "unit")})
sys.exit(0 if done.file_path else 1)
