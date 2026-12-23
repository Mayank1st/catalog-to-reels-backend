"""Imports and products."""
from typing import Sequence

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.models import Import, Product

RUNNING = Import.state == "running"


def last_import(db: Session, brand_id: int) -> Import | None:
    return db.scalar(select(Import).where(Import.brand_id == brand_id))


def is_importing(db: Session, brand_id: int) -> bool:
    return db.scalar(select(Import.id).where(Import.brand_id == brand_id, RUNNING)) is not None


def new_import(db: Session, brand_id: int, source: str) -> Import:
    """Takes the place of the brand's last one."""
    db.execute(delete(Import).where(Import.brand_id == brand_id))
    job = Import(brand_id=brand_id, source=source, state="running")
    db.add(job)
    db.flush()
    return job


def fail_running_imports(db: Session, **values) -> None:
    """Of every brand: only for when the app starts."""
    db.execute(update(Import).where(RUNNING).values(state="failed", **values))


def products(db: Session, brand_id: int, import_id: int | None = None) -> Sequence[Product]:
    """The active ones, or those that a running import has saved so far."""
    which = Product.active if import_id is None else Product.import_id == import_id
    return db.scalars(select(Product).where(Product.brand_id == brand_id, which).order_by(Product.id)).all()


def for_sale(db: Session, brand_id: int) -> Sequence[Product]:
    return db.scalars(select(Product).where(Product.brand_id == brand_id, Product.active, Product.available)
                      .order_by(Product.published_at.desc(), Product.id)).all()


def photos_for_sale(db: Session, brand_id: int) -> int:
    """How many different photos the products for sale have."""
    return db.scalar(select(func.count(Product.photo_hash.distinct())).where(Product.brand_id == brand_id, Product.active, Product.available))


def save_product(db: Session, brand_id: int, source_id: str, **values) -> None:
    """New, or over the one with the same source id. A new one is not active until its import is done."""
    db.execute(insert(Product).values(brand_id=brand_id, source_id=source_id, active=False, **values)
               .on_conflict_do_update(index_elements=["brand_id", "source_id"], set_=values))


def activate(db: Session, brand_id: int, import_id: int) -> None:
    """From now on the catalog is what this import brought."""
    db.execute(update(Product).where(Product.brand_id == brand_id).values(active=Product.import_id == import_id))
