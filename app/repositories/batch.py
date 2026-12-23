from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Batch

RUNNING = Batch.state.not_in(["review", "failed"])


def latest(db: Session, brand_id: int) -> Batch | None:
    return db.scalar(select(Batch).where(Batch.brand_id == brand_id).order_by(Batch.id.desc()).limit(1))


def by_key(db: Session, brand_id: int, idem_key: str) -> Batch | None:
    return db.scalar(select(Batch).where(Batch.brand_id == brand_id, Batch.idem_key == idem_key))


def is_running(db: Session, brand_id: int) -> bool:
    return db.scalar(select(Batch.id).where(Batch.brand_id == brand_id, RUNNING)) is not None


def running(db: Session) -> Sequence[Batch]:
    """Of every brand: only for when the app starts."""
    return db.scalars(select(Batch).where(RUNNING)).all()
