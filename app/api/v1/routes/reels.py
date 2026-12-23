from fastapi import APIRouter

from app.api.deps import CurrentBrandId
from app.api.errors import error_responses
from app.schemas.reel import DecisionRequest, DecisionResponse
from app.services import review as review_service

router = APIRouter(prefix="/reels", tags=["reels"])


@router.post(
    "/{reel_id}/decision",
    response_model=DecisionResponse,
    responses=error_responses(401, 404, 409),
)
def decide_reel(reel_id: int, body: DecisionRequest, brand_id: CurrentBrandId):
    return review_service.decide_reel(brand_id, reel_id, body.decision)
