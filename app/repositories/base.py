"""Two queries that every table with a brand_id can use.

Both always filter by brand, so one brand can never read or change another brand's row.
"""
from sqlalchemy import select, update
from sqlalchemy.orm import Session


def get_row(db: Session, model, brand_id: int, row_id: int):
    """The row, or None. A row of another brand also gives None."""
    query = select(model).where(model.id == row_id, model.brand_id == brand_id)
    return db.scalar(query)


def update_row(
    db: Session, model, brand_id: int, row_id: int, conditions: tuple = (), **values
) -> bool:
    """Set these columns, but only if the row also meets `conditions`. Returns True if it was changed."""
    query = (
        update(model)
        .where(model.id == row_id, model.brand_id == brand_id, *conditions)
        .values(**values)
    )
    result = db.execute(query)
    return result.rowcount > 0
