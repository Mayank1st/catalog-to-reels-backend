from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import LoginNeeded
from app.core.security import is_password_correct
from app.models import User
from app.repositories import user as user_repository
from app.schemas.auth import LoginRequest, UserResponse


def login(db: Session, request: LoginRequest) -> User:
    username = request.username.strip().lower()
    user = user_repository.get_by_username(db, username)
    if user is None or not is_password_correct(request.password, user.password_hash):
        raise LoginNeeded("Wrong username or password")
    return user


def get_logged_in_user(db: Session, user_id: int | None) -> User:
    """`user_id` comes from the session cookie. It is None when nobody is logged in."""
    if user_id is None:
        raise LoginNeeded("Log in first")
    user = user_repository.get_by_id(db, user_id)
    if user is None:
        raise LoginNeeded("Log in first")
    return user


def build_user_response(user: User) -> UserResponse:
    return UserResponse(
        username=user.username, brand_name=user.brand.name, mode=settings.ai_mode
    )
