"""The app's own errors as HTTP replies."""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.exceptions import AppError, Conflict, Invalid, LoginNeeded, NotFound
from app.schemas.error import Error

STATUS = {LoginNeeded: 401, NotFound: 404, Conflict: 409, Invalid: 422}
MEANING = {401: "Not logged in", 404: "Not there, or another brand's", 409: "Not possible now"}


def add_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    def reply(_: Request, error: AppError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, STATUS[type(error)])


def errors(*statuses: int) -> dict:
    """For a route's `responses`, so /docs lists them. FastAPI adds 422 by itself."""
    return {s: {"model": Error, "description": MEANING[s]} for s in statuses}
