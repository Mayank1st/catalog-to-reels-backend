from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Batch

IS_RUNNING = Batch.state.not_in(["review", "failed"])


def get_latest(db: Session, brand_id: int) -> Batch | None:
    query = select(Batch).where(Batch.brand_id == brand_id).order_by(Batch.id.desc()).limit(1)
    return db.scalar(query)


def get_by_run_token(db: Session, brand_id: int, run_token: str) -> Batch | None:
    query = select(Batch).where(Batch.brand_id == brand_id, Batch.idem_key == run_token)
    return db.scalar(query)


def has_running_batch(db: Session, brand_id: int) -> bool:
    query = select(Batch.id).where(Batch.brand_id == brand_id, IS_RUNNING)
    return db.scalar(query) is not None


def get_running_batches_of_all_brands(db: Session) -> Sequence[Batch]:
    """Only for when the app starts."""
    return db.scalars(select(Batch).where(IS_RUNNING)).all()
