"""Turns the app's own errors into HTTP replies."""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.exceptions import AppError, Conflict, Invalid, LoginNeeded, NotFound
from app.schemas.error import ErrorResponse

STATUS_CODES = {
    LoginNeeded: 401,
    NotFound: 404,
    Conflict: 409,
    Invalid: 422,
}

DESCRIPTIONS = {
    401: "Not logged in",
    404: "Not there, or another brand's",
    409: "Not possible now",
}


def handle_app_error(request: Request, error: AppError) -> JSONResponse:
    status_code = STATUS_CODES[type(error)]
    return JSONResponse({"detail": str(error)}, status_code=status_code)


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, handle_app_error)


def error_responses(*status_codes: int) -> dict:
    """The errors a route can answer with, so that they are listed on /docs."""
    responses = {}
    for status_code in status_codes:
        responses[status_code] = {
            "model": ErrorResponse,
            "description": DESCRIPTIONS[status_code],
        }
    return responses
