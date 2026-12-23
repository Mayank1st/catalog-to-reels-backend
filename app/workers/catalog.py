"""An import: every product's photo is saved and cut out. The new catalog replaces the old one only at the end."""
import hashlib
import io
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from PIL import Image, ImageOps

from app.core.config import settings
from app.integrations import photos
from app.media import cutout
from app.schemas.catalog import ImportedProduct, RowError
from app.services import progress

log = logging.getLogger("catalog")

PHOTOS_AT_ONCE = 6
MAX_PHOTO_SIDE = 1400


def run_import(brand_id: int, import_id: int, load_products) -> None:
    try:
        products, errors = load_products()
        progress.save_import_total(brand_id, import_id, len(products))
        if errors:  # a bad row rejects the whole file
            progress.fail_import(brand_id, import_id, errors)
            return
        if not products:
            empty = RowError(row=0, message="the catalog is empty")
            progress.fail_import(brand_id, import_id, [empty])
            return

        errors = _save_products(brand_id, import_id, products)
        if len(errors) == len(products):  # not one photo could be saved
            progress.fail_import(brand_id, import_id, errors)
        else:
            progress.finish_import(brand_id, import_id, errors)
    except Exception as error:
        log.exception("import failed")
        message = f"The source could not be read ({type(error).__name__})."
        progress.fail_import(brand_id, import_id, [RowError(row=0, message=message)])


def _save_products(
    brand_id: int, import_id: int, products: list[ImportedProduct]
) -> list[RowError]:
    """Save several products at the same time. Returns the ones whose photo failed."""
    errors = []
    with ThreadPoolExecutor(PHOTOS_AT_ONCE) as pool:
        product_by_job = {}
        for product in products:
            job = pool.submit(_save_product, brand_id, import_id, product)
            product_by_job[job] = product

        for job in as_completed(product_by_job):
            product = product_by_job[job]
            try:
                job.result()
            except Exception as error:
                log.warning("photo failed: %s", error)
                message = f"{product.title}: the photo could not be saved"
                errors.append(RowError(row=product.row, message=message))
    return errors


def _save_product(brand_id: int, import_id: int, product: ImportedProduct) -> None:
    photo_bytes = photos.fetch(product.image_url)
    photo = ImageOps.exif_transpose(Image.open(io.BytesIO(photo_bytes)))  # turn it upright
    original_width, original_height = photo.size
    photo = _prepare_photo(photo)

    # The hash of the pixels is the file name, so the same photo is saved only once
    photo_hash = hashlib.sha256(photo.tobytes()).hexdigest()[:16]
    photo_path = _save_photo(brand_id, photo, photo_hash)

    cutout_path = cutout.cut_out(photo_path)
    if cutout_path is None:
        cutout_path = cutout.card(photo_path)

    progress.save_product(
        brand_id,
        import_id,
        source_id=product.id,
        title=product.title,
        description=product.description,
        price=product.price,
        currency=product.currency,
        tags=product.tags,
        published_at=product.published_at,
        available=product.available,
        photo_path=str(photo_path),
        photo_hash=photo_hash,
        photo_size=f"{original_width}x{original_height}",
        cutout_path=str(cutout_path),
    )


def _prepare_photo(photo: Image.Image) -> Image.Image:
    """At most 1400 pixels on a side, without transparency."""
    photo.thumbnail((MAX_PHOTO_SIDE, MAX_PHOTO_SIDE))
    if photo.mode == "RGB":
        return photo
    photo = photo.convert("RGBA")
    white = Image.new("RGBA", photo.size, "white")  # clear areas become white, not black
    return Image.alpha_composite(white, photo).convert("RGB")


def _save_photo(brand_id: int, photo: Image.Image, photo_hash: str) -> Path:
    path = settings.data_dir / "photos" / str(brand_id) / f"{photo_hash}.jpg"
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written under another name first, so a half-written photo is never used
    temporary_path = path.with_suffix(f".{threading.get_ident()}.tmp")
    photo.save(temporary_path, "JPEG", quality=92)
    temporary_path.replace(path)
    return path
