from fastapi import APIRouter, Request

from app.api.deps import CurrentUser, ReadDb
from app.api.errors import errors
from app.schemas.auth import Credentials, Me
from app.services import auth

router = APIRouter(tags=["auth"])


@router.post("/login", response_model=Me, responses=errors(401))
def login(body: Credentials, request: Request, db: ReadDb):
    user = auth.login(db, body)
    request.session["user_id"] = user.id
    return auth.me(user)


@router.post("/logout", status_code=204)
def logout(request: Request):
    request.session.clear()


@router.get("/me", response_model=Me, responses=errors(401))
def me(user: CurrentUser):
    return auth.me(user)
