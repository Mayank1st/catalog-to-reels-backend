from fastapi import APIRouter

from app.api.deps import Brand
from app.api.errors import errors
from app.schemas.reel import Choice, Decided
from app.services import review

router = APIRouter(prefix="/reels", tags=["reels"])


@router.post("/{reel_id}/decision", response_model=Decided, responses=errors(401, 404, 409))
def decide(reel_id: int, body: Choice, brand: Brand):
    return review.decide(brand, reel_id, body.decision)
