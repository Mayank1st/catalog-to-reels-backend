"""Puts the app together. No routes and no SQL here."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.middleware.sessions import SessionMiddleware

from app.api.errors import add_handlers
from app.api.v1.router import router
from app.core import logging as app_logging
from app.core.config import settings
from app.core.security import session_key
from app.db.init import init
from app.workers import runner

log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init()
    log.info("AI mode: %s", "LIVE" if settings.ai_mode == "live" else "FAKE. No AI service is called and no clip or verdict is real")
    runner.resume()
    yield


async def no_store(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-store")
    return response


def create_app() -> FastAPI:
    app_logging.setup()
    app = FastAPI(title="Catalog to Reels", lifespan=lifespan)
    app.add_middleware(SessionMiddleware, secret_key=session_key(), same_site="lax", max_age=7 * 86400)
    app.middleware("http")(no_store)
    add_handlers(app)
    app.include_router(router)
    return app


app = create_app()
