"""Puts the app together. No routes and no SQL here."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.middleware.sessions import SessionMiddleware

from app.api.errors import add_error_handlers
from app.api.v1.router import router
from app.core.config import settings
from app.core.logging import setup_logging
from app.core.security import get_session_key
from app.db.init import init_database
from app.workers import runner

log = logging.getLogger("api")
SEVEN_DAYS = 7 * 24 * 3600


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs once when the app starts. The part after `yield` would run when it stops."""
    init_database()
    if settings.ai_mode == "live":
        log.info("AI mode: LIVE")
    else:
        log.info("AI mode: FAKE. No AI service is called and no clip or verdict is real")
    runner.resume_unfinished_work()
    yield


async def disable_caching(request: Request, call_next):
    """The browser must always ask again for data. Files set their own Cache-Control, which is kept."""
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-store")
    return response


def create_app() -> FastAPI:
    setup_logging()
    app = FastAPI(title="Catalog to Reels", lifespan=lifespan)
    app.add_middleware(
        SessionMiddleware,
        secret_key=get_session_key(),
        same_site="lax",
        max_age=SEVEN_DAYS,
    )
    app.middleware("http")(disable_caching)
    add_error_handlers(app)
    app.include_router(router)
    return app


app = create_app()
