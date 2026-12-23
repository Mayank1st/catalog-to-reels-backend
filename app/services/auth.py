from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import LoginNeeded
from app.core.security import password_ok
from app.models import User
from app.repositories import user as users
from app.schemas.auth import Credentials, Me


def login(db: Session, body: Credentials) -> User:
    user = users.by_name(db, body.username.strip().lower())
    if not user or not password_ok(body.password, user.password_hash):
        raise LoginNeeded("Wrong username or password")
    return user


def current_user(db: Session, user_id: int | None) -> User:
    user = users.get(db, user_id)
    if not user:
        raise LoginNeeded("Log in first")
    return user


def me(user: User) -> Me:
    return Me(username=user.username, brand_name=user.brand.name, mode=settings.ai_mode)
