"""Every table that holds a brand's data has a brand_id, and is only reached through a function that takes one."""
from sqlalchemy import select, update
from sqlalchemy.orm import Session


def get(db: Session, model, brand_id: int, row_id: int):
    """The row, or None: also when it belongs to another brand."""
    return db.scalar(select(model).where(model.id == row_id, model.brand_id == brand_id))


def change(db: Session, model, brand_id: int, row_id: int, *only_if, **values) -> bool:
    """Set these columns, if the row is this brand's and `only_if` holds. Says whether it did."""
    return db.execute(update(model).where(model.id == row_id, model.brand_id == brand_id, *only_if).values(**values)).rowcount > 0
