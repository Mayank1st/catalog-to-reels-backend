"""What routes ask for: a session to read with, and who is logged in. The brand always comes from the login, never from the request."""
from typing import Annotated, Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db.session import read
from app.models import User
from app.services import auth


def read_session() -> Iterator[Session]:
    """Services that write open their own transaction, because where it begins and ends is part of the rule it protects."""
    with read() as db:
        yield db


ReadDb = Annotated[Session, Depends(read_session, scope="function")]  # closed before the reply is sent, however long a video takes


def current_user(request: Request, db: ReadDb) -> User:
    return auth.current_user(db, request.session.get("user_id"))


CurrentUser = Annotated[User, Depends(current_user)]


def current_brand(user: CurrentUser) -> int:
    return user.brand_id


Brand = Annotated[int, Depends(current_brand)]
