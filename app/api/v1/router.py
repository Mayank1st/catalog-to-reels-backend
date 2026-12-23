from fastapi import APIRouter

from app.api.v1.routes import auth, batches, catalog, media, quota, reels, shots

router = APIRouter(prefix="/api")
for routes in (auth, catalog, batches, reels, shots, quota, media):
    router.include_router(routes.router)
