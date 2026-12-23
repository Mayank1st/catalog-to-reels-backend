from fastapi import APIRouter, Request

from app.api.deps import CurrentUser, DbSession
from app.api.errors import error_responses
from app.schemas.auth import LoginRequest, UserResponse
from app.services import auth as auth_service

router = APIRouter(tags=["auth"])


@router.post("/login", response_model=UserResponse, responses=error_responses(401))
def login(body: LoginRequest, request: Request, db: DbSession):
    user = auth_service.login(db, body)
    request.session["user_id"] = user.id
    return auth_service.build_user_response(user)


@router.post("/logout", status_code=204)
def logout(request: Request):
    request.session.clear()


@router.get("/me", response_model=UserResponse, responses=error_responses(401))
def get_me(user: CurrentUser):
    return auth_service.build_user_response(user)
