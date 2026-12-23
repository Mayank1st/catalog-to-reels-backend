"""The catalog: showing products and starting an import. workers/catalog.py does the import itself."""
from typing import Callable

from sqlalchemy.orm import Session

from app.core.exceptions import Conflict, Invalid, NotFound
from app.db.session import write
from app.integrations import mock_shop
from app.models import Import, Product
from app.repositories import base as base_repository
from app.repositories import batch as batch_repository
from app.repositories import catalog as catalog_repository
from app.schemas.catalog import (
    CatalogResponse,
    ImportedProduct,
    ImportResponse,
    ImportStartedResponse,
    ProductResponse,
    RowError,
)
from app.services.csv_import import parse_csv
from app.workers import runner

MAX_FILE_BYTES = 2_000_000

# A function that gives the products to import and the rows that are wrong
LoadProducts = Callable[[], tuple[list[ImportedProduct], list[RowError]]]


# ---------- Showing ----------

def get_catalog(db: Session, brand_id: int) -> CatalogResponse:
    last_import = catalog_repository.get_last_import(db, brand_id)

    if last_import is not None and last_import.state == "running":
        products = catalog_repository.get_products_of_import(db, brand_id, last_import.id)
    else:
        products = catalog_repository.get_active_products(db, brand_id)

    return CatalogResponse(
        products=[build_product_response(product) for product in products],
        last_import=_build_import_response(last_import),
    )


def get_product(db: Session, brand_id: int, product_id: int) -> Product:
    product = base_repository.get_row(db, Product, brand_id, product_id)
    if product is None:
        raise NotFound()
    return product


def get_cutout_path(db: Session, brand_id: int, product_id: int) -> str:
    product = get_product(db, brand_id, product_id)
    if product.cutout_path is None:
        raise NotFound()
    return product.cutout_path


def build_product_response(product: Product) -> ProductResponse:
    # The hash changes when the photo changes, so the browser never shows an old one
    photo_url = f"/api/products/{product.id}/photo?v={product.photo_hash}"
    cutout_url = None
    if product.cutout_path:
        cutout_url = f"/api/products/{product.id}/cutout?v={product.photo_hash}"

    return ProductResponse(
        id=str(product.id),
        title=product.title,
        price=product.price,
        currency=product.currency,
        available_for_sale=product.available,
        published_at=product.published_at,
        photo_url=photo_url,
        cutout_url=cutout_url,
    )


def _build_import_response(last_import: Import | None) -> ImportResponse | None:
    if last_import is None:
        return None
    return ImportResponse(
        source=last_import.source,
        state=last_import.state,
        done=last_import.done,
        total=last_import.total,
        errors=last_import.errors,
        finished_at=last_import.finished_at,
    )


# ---------- Importing ----------

def import_mock_shop(brand_id: int) -> ImportStartedResponse:
    def load_products():
        return mock_shop.fetch_products(), []

    return start_import(brand_id, "mock.shop", load_products)


def import_csv(brand_id: int, filename: str | None, data: bytes) -> ImportStartedResponse:
    if len(data) > MAX_FILE_BYTES:
        raise Invalid("The file is larger than 2 MB")
    # Read now, not in the background, so that an unusable file is refused at once
    products, errors = parse_csv(data)

    def load_products():
        return products, errors

    source = filename or "catalog.csv"
    return start_import(brand_id, source[:80], load_products)


def start_import(
    brand_id: int, source: str, load_products: LoadProducts
) -> ImportStartedResponse:
    with write() as db:
        if batch_repository.has_running_batch(db, brand_id):
            raise Conflict("A batch is using this catalog. Import when it finishes.")
        if catalog_repository.has_running_import(db, brand_id):
            raise Conflict("An import is already running")
        new_import = catalog_repository.create_import(db, brand_id, source)

    runner.start_import(brand_id, new_import.id, load_products)
    return ImportStartedResponse()
