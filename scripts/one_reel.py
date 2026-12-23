"""One product to one finished reel, without the web app: director, three clips, critic, voice, captions, music.

    python scripts/one_reel.py          uses AI_MODE from .env (fake by default)

Uses at most 1 video clip, and none if check_providers.py has already made one. It counts against the app's own daily limit.
"""
import shutil
import sys

from common import CLIP, PHOTO, PRODUCT, config, db, script_brand

config.VIDEO_SHOTS_PER_BATCH, config.VIDEO_REDOS_PER_BATCH = 1, 0  # before the budget agent's rules are read
from backend import worker  # noqa: E402
from backend.catalog import card, cut_out  # noqa: E402

brand = script_brand()
photo = config.DATA / "photos" / "one-reel.jpg"
photo.parent.mkdir(exist_ok=True)
shutil.copy(PHOTO, photo)
cut = cut_out(photo) or card(photo)
with db.write() as con:
    n = con.execute("SELECT COUNT(*) FROM batches").fetchone()[0] + 1
    product = con.execute(
        "INSERT INTO products (brand_id, source_id, title, description, price, currency, tags, published_at, available, photo_path, photo_hash, photo_size,"
        " cutout_path, import_id) VALUES (?, ?, ?, ?, ?, ?, ?, '2023-02-03', 1, ?, 'fixture', '1400x1400', ?, 0)",
        (brand, f"one-reel-{n}", *(PRODUCT[k] for k in ("title", "description", "price", "currency", "tags")), str(photo), str(cut))).lastrowid
    batch = con.execute("INSERT INTO batches (brand_id, idem_key, mode, state, started_at) VALUES (?, ?, ?, 'directing', ?)", (brand, f"one-{n}", config.MODE, db.now())).lastrowid
    reel = con.execute("INSERT INTO reels (brand_id, batch_id, product_id, rank, reason) VALUES (?, ?, ?, 1, 'fixture')", (brand, batch, product)).lastrowid
if config.MODE == "live" and CLIP.exists():
    row = db.one("SELECT * FROM batches WHERE id = ?", batch)
    worker._direct(row)
    db.run("UPDATE shots SET decision = 'cheap', decision_reason = 'One clip only, and the hero has it.' WHERE reel_id = ?", reel)
    db.run("UPDATE shots SET decision = 'video', decision_reason = 'Reuses the clip made by check_providers.py.', clip_path = ? WHERE reel_id = ? AND role = 'hero'",
           str(CLIP), reel)
    print(f"Reusing {CLIP}, so no video clip is spent.")
worker.run_batch(batch)
r = db.one("SELECT * FROM reels WHERE id = ?", reel)
print(f"mode={config.MODE} state={r['state']} error={r['error']}\nfile={r['file_path']}")
for c in db.rows("SELECT purpose, provider, state, units, unit FROM ai_calls WHERE batch_id = ? ORDER BY id", batch):
    print(dict(c))
sys.exit(0 if r["file_path"] else 1)
