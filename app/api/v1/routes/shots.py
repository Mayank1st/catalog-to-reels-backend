from fastapi import APIRouter

from app.api.deps import CurrentBrandId
from app.api.errors import error_responses
from app.schemas.shot import RedoRequest, RedoResponse
from app.services import review as review_service

router = APIRouter(prefix="/shots", tags=["shots"])


@router.post(
    "/{shot_id}/redo",
    status_code=202,
    response_model=RedoResponse,
    responses=error_responses(401, 404, 409),
)
def redo_shot(shot_id: int, body: RedoRequest, brand_id: CurrentBrandId):
    return review_service.redo_shot(brand_id, shot_id, body.comment)
