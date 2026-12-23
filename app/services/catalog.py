"""The catalog: reading a CSV, starting an import, showing products. workers/catalog.py does the import itself."""
import csv
import io
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy.orm import Session

from app.core.clock import stamp
from app.core.exceptions import Conflict, Invalid, NotFound
from app.db.session import write
from app.integrations import mock_shop
from app.models import Product
from app.repositories import base
from app.repositories import batch as batches
from app.repositories import catalog
from app.schemas.catalog import Catalog, ImportOut, ImportStarted, ProductOut
from app.workers import runner

COLUMNS = ["id", "title", "description", "price", "currency", "tags", "image_url", "published_at"]
MAX_FILE = 2_000_000
MAX_ROWS = 500


# ---------- Showing ----------

def product_out(p: Product) -> ProductOut:
    return ProductOut(id=str(p.id), title=p.title, price=p.price, currency=p.currency, available_for_sale=p.available, published_at=p.published_at,
                      photo_url=f"/api/products/{p.id}/photo?v={p.photo_hash}",
                      cutout_url=f"/api/products/{p.id}/cutout?v={p.photo_hash}" if p.cutout_path else None)


def view(db: Session, brand_id: int) -> Catalog:
    job = catalog.last_import(db, brand_id)
    running = job and job.state == "running"
    return Catalog(products=[product_out(p) for p in catalog.products(db, brand_id, job.id if running else None)],
                   last_import=job and ImportOut(source=job.source, state=job.state, done=job.done, total=job.total, errors=job.errors,
                                                 finished_at=job.finished_at))


def photo(db: Session, brand_id: int, product_id: int) -> str:
    return _product(db, brand_id, product_id).photo_path


def cutout(db: Session, brand_id: int, product_id: int) -> str:
    path = _product(db, brand_id, product_id).cutout_path
    if not path:
        raise NotFound
    return path


def _product(db: Session, brand_id: int, product_id: int) -> Product:
    product = base.get(db, Product, brand_id, product_id)
    if not product:
        raise NotFound
    return product


# ---------- Importing ----------

def begin(brand_id: int, source: str, load) -> ImportStarted:
    """Start an import in the background. `load` returns (products, row errors)."""
    with write() as db:
        if batches.is_running(db, brand_id):
            raise Conflict("A batch is using this catalog. Import when it finishes.")
        if catalog.is_importing(db, brand_id):
            raise Conflict("An import is already running")
        import_id = catalog.new_import(db, brand_id, source).id
    runner.start_import(brand_id, import_id, load)
    return ImportStarted()


def import_mock_shop(brand_id: int) -> ImportStarted:
    return begin(brand_id, "mock.shop", lambda: (mock_shop.products(), []))


def import_csv(brand_id: int, filename: str | None, data: bytes) -> ImportStarted:
    if len(data) > MAX_FILE:
        raise Invalid("The file is larger than 2 MB")
    parsed = parse_csv(data)
    return begin(brand_id, (filename or "catalog.csv")[:80], lambda: parsed)


def parse_csv(data: bytes) -> tuple[list[dict], list[dict]]:
    """Return (products, row errors). Any bad row rejects the file, so nothing is half imported."""
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise Invalid(f"Missing columns: {', '.join(missing)}")
        lines = list(reader)
    except (UnicodeDecodeError, csv.Error) as e:
        raise Invalid("This is not a UTF-8 CSV file") from e
    if not 1 <= len(lines) <= MAX_ROWS:
        raise Invalid(f"The file needs 1 to {MAX_ROWS} product rows")
    products, errors, seen = [], [], set()
    for number, line in enumerate(lines, 2):  # row 1 is the header
        p = {c: (line[c] or "").strip() for c in COLUMNS}
        problem = _row_problem(p, seen)
        if problem:
            errors.append({"row": number, "message": problem})
            continue
        seen.add(p["id"])
        products.append({**p, "row": number, "price": f"{Decimal(p['price']):.2f}", "currency": p["currency"].upper(), "available": True})
    return products, errors


def _row_problem(p: dict, seen: set) -> str | None:
    for c in ("id", "title", "price", "currency", "image_url", "published_at"):
        if not p[c]:
            return f"{c} is missing"
    if p["id"] in seen:
        return f"id {p['id']} appears twice"
    if len(p["title"]) > 120 or len(p["description"]) > 5000:
        return "title or description is too long"
    try:
        price = Decimal(p["price"])
        if not (price.is_finite() and 0 < price < 1_000_000):
            return "price must be above 0"
    except InvalidOperation:
        return "price is not a number"
    if not (len(p["currency"]) == 3 and p["currency"].isalpha()):
        return "currency must be a 3-letter code"
    if not p["image_url"].startswith("https://"):
        return "image_url must start with https://"
    try:
        date = datetime.fromisoformat(p["published_at"])
        p["published_at"] = stamp(date.astimezone(timezone.utc) if date.tzinfo else date)
    except ValueError:
        return "published_at is not a date"
    return None
