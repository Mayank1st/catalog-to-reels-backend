"""Imports and products."""
from typing import Sequence

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.models import Import, Product

IS_RUNNING = Import.state == "running"


# ---------- Imports ----------

def get_last_import(db: Session, brand_id: int) -> Import | None:
    return db.scalar(select(Import).where(Import.brand_id == brand_id))


def has_running_import(db: Session, brand_id: int) -> bool:
    query = select(Import.id).where(Import.brand_id == brand_id, IS_RUNNING)
    return db.scalar(query) is not None


def create_import(db: Session, brand_id: int, source: str) -> Import:
    """Each brand keeps only its last import, so the earlier one is deleted."""
    db.execute(delete(Import).where(Import.brand_id == brand_id))
    new_import = Import(brand_id=brand_id, source=source, state="running")
    db.add(new_import)
    db.flush()  # gives it an id
    return new_import


def fail_running_imports_of_all_brands(db: Session, errors: list[dict], finished_at: str) -> None:
    """Only for when the app starts."""
    query = (
        update(Import)
        .where(IS_RUNNING)
        .values(state="failed", errors=errors, finished_at=finished_at)
    )
    db.execute(query)


# ---------- Products ----------

def get_active_products(db: Session, brand_id: int) -> Sequence[Product]:
    query = (
        select(Product)
        .where(Product.brand_id == brand_id, Product.active)
        .order_by(Product.id)
    )
    return db.scalars(query).all()


def get_products_of_import(db: Session, brand_id: int, import_id: int) -> Sequence[Product]:
    """What a running import has saved so far."""
    query = (
        select(Product)
        .where(Product.brand_id == brand_id, Product.import_id == import_id)
        .order_by(Product.id)
    )
    return db.scalars(query).all()


def get_products_for_sale(db: Session, brand_id: int) -> Sequence[Product]:
    """The newest first."""
    query = (
        select(Product)
        .where(Product.brand_id == brand_id, Product.active, Product.available)
        .order_by(Product.published_at.desc(), Product.id)
    )
    return db.scalars(query).all()


def count_photos_for_sale(db: Session, brand_id: int) -> int:
    """How many different photos the products for sale have."""
    query = select(func.count(Product.photo_hash.distinct())).where(
        Product.brand_id == brand_id, Product.active, Product.available
    )
    return db.scalar(query)


def save_product(db: Session, brand_id: int, source_id: str, **values) -> None:
    """Insert the product, or update it if this brand already has one with the same source id.

    A new product is not active until its import is done.
    """
    query = insert(Product).values(brand_id=brand_id, source_id=source_id, active=False, **values)
    query = query.on_conflict_do_update(index_elements=["brand_id", "source_id"], set_=values)
    db.execute(query)


def activate_products_of_import(db: Session, brand_id: int, import_id: int) -> None:
    """From now on, the catalog is exactly what this import brought."""
    query = (
        update(Product)
        .where(Product.brand_id == brand_id)
        .values(active=Product.import_id == import_id)
    )
    db.execute(query)
