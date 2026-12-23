from fastapi import APIRouter

from app.api.v1.routes import auth, batches, catalog, media, quota, reels, shots

router = APIRouter(prefix="/api")
router.include_router(auth.router)
router.include_router(catalog.router)
router.include_router(batches.router)
router.include_router(reels.router)
router.include_router(shots.router)
router.include_router(quota.router)
router.include_router(media.router)
