"""What routes ask for. FastAPI runs these functions first and passes their results to the route.

The brand always comes from the login cookie, never from the request.
"""
from typing import Annotated, Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db.session import read
from app.models import User
from app.services import auth as auth_service


def get_db() -> Iterator[Session]:
    """A session for reading. Services that write open their own transaction."""
    with read() as db:
        yield db


# scope="function" closes the session before the reply is sent, however long a video takes to send
DbSession = Annotated[Session, Depends(get_db, scope="function")]


def get_current_user(request: Request, db: DbSession) -> User:
    user_id = request.session.get("user_id")
    return auth_service.get_logged_in_user(db, user_id)


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_brand_id(user: CurrentUser) -> int:
    return user.brand_id


CurrentBrandId = Annotated[int, Depends(get_current_brand_id)]
