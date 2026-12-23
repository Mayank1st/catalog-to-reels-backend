"""Photos and videos. FileResponse also lets a video player jump to any second."""
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse

from app.api.deps import CurrentBrandId, DbSession
from app.api.errors import error_responses
from app.schemas.reel import VideoQuery
from app.services import catalog as catalog_service
from app.services import review as review_service

router = APIRouter(
    tags=["media"],
    default_response_class=FileResponse,
    responses=error_responses(401, 404),
)

# Without this header, main.py would tell the browser to load every picture again each time
CACHE_ONE_HOUR = {"Cache-Control": "private, max-age=3600"}


@router.get("/products/{product_id}/photo")
def get_product_photo(product_id: int, brand_id: CurrentBrandId, db: DbSession):
    product = catalog_service.get_product(db, brand_id, product_id)
    return FileResponse(product.photo_path, media_type="image/jpeg", headers=CACHE_ONE_HOUR)


@router.get("/products/{product_id}/cutout")
def get_product_cutout(product_id: int, brand_id: CurrentBrandId, db: DbSession):
    cutout_path = catalog_service.get_cutout_path(db, brand_id, product_id)
    return FileResponse(cutout_path, media_type="image/png", headers=CACHE_ONE_HOUR)


@router.get("/reels/{reel_id}/video")
def get_reel_video(
    reel_id: int,
    query: Annotated[VideoQuery, Query()],
    brand_id: CurrentBrandId,
    db: DbSession,
):
    video = review_service.get_reel_video(db, brand_id, reel_id)
    if query.download:
        disposition = "attachment"  # the browser saves the file
    else:
        disposition = "inline"  # the browser plays the file
    return FileResponse(
        video.path,
        media_type="video/mp4",
        filename=video.download_name,
        content_disposition_type=disposition,
        headers=CACHE_ONE_HOUR,
    )


@router.get("/critic-results/{result_id}/frames/{frame_number}")
def get_critic_frame(
    result_id: int, frame_number: int, brand_id: CurrentBrandId, db: DbSession
):
    frame_path = review_service.get_critic_frame_path(db, brand_id, result_id, frame_number)
    return FileResponse(frame_path, media_type="image/jpeg", headers=CACHE_ONE_HOUR)
