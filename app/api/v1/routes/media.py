"""Files. FileResponse also answers the range requests a video player makes when a person seeks."""
from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.api.deps import Brand, ReadDb
from app.api.errors import errors
from app.services import catalog, review

router = APIRouter(tags=["media"], default_response_class=FileResponse, responses=errors(401, 404))


def _is(media_type: str) -> dict:
    return {200: {"content": {media_type: {}}}}


def _file(path: str, **options) -> FileResponse:
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"}, **options)


@router.get("/products/{product_id}/photo", responses=_is("image/jpeg"))
def photo(product_id: int, brand: Brand, db: ReadDb):
    return _file(catalog.photo(db, brand, product_id))


@router.get("/products/{product_id}/cutout", responses=_is("image/png"))
def cutout(product_id: int, brand: Brand, db: ReadDb):
    return _file(catalog.cutout(db, brand, product_id))


@router.get("/reels/{reel_id}/video", responses=_is("video/mp4"))
def reel_video(reel_id: int, brand: Brand, db: ReadDb, download: bool = False):
    path, name = review.video(db, brand, reel_id)
    return _file(path, media_type="video/mp4", filename=name, content_disposition_type="attachment" if download else "inline")


@router.get("/critic-results/{result_id}/frames/{n}", responses=_is("image/jpeg"))
def critic_frame(result_id: int, n: int, brand: Brand, db: ReadDb):
    return _file(review.critic_frame(db, brand, result_id, n))
