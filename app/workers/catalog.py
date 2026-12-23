"""An import: every product's photo is saved once and cut out. The new catalog replaces the old one only at the end."""
import hashlib
import io
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from PIL import Image, ImageOps

from app.core.config import settings
from app.integrations import photos
from app.media import cutout
from app.services import progress

log = logging.getLogger("catalog")


def run_import(brand_id: int, import_id: int, load) -> None:
    fail = lambda errors: progress.import_failed(brand_id, import_id, errors)
    try:
        products, errors = load()
        progress.import_loaded(brand_id, import_id, len(products))
        if errors:
            return fail(errors)
        with ThreadPoolExecutor(6) as pool:
            jobs = {pool.submit(_save, brand_id, import_id, p): p for p in products}
            for job in as_completed(jobs):
                try:
                    job.result()
                except Exception as e:
                    log.warning("photo failed: %s", e)
                    errors.append({"row": jobs[job]["row"], "message": f"{jobs[job]['title']}: the photo could not be saved"})
        if len(errors) == len(products):
            return fail(errors or [{"row": 0, "message": "the catalog is empty"}])
        progress.import_finished(brand_id, import_id, errors)
    except Exception as e:
        log.exception("import failed")
        fail([{"row": 0, "message": f"The source could not be read ({type(e).__name__})."}])


def _save(brand_id: int, import_id: int, p: dict) -> None:
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(photos.fetch(p["image_url"]))))
    width, height = image.size
    image.thumbnail((1400, 1400))
    if image.mode != "RGB":  # clear areas become white, not black
        image = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image).convert("RGB")
    digest = hashlib.sha256(image.tobytes()).hexdigest()[:16]
    path = settings.data_dir / "photos" / str(brand_id) / f"{digest}.jpg"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
        image.save(tmp, "JPEG", quality=92)
        tmp.replace(path)
    progress.product_saved(brand_id, import_id, source_id=p["id"], photo_path=str(path), photo_hash=digest, photo_size=f"{width}x{height}",
                           cutout_path=str(cutout.cut_out(path) or cutout.card(path)),
                           **{k: p[k] for k in ("title", "description", "price", "currency", "tags", "published_at", "available")})
