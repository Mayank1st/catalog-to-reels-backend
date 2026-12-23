from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User


def get(db: Session, user_id: int | None) -> User | None:
    return db.scalar(select(User).where(User.id == user_id))


def by_name(db: Session, username: str) -> User | None:
    return db.scalar(select(User).where(User.username == username))
