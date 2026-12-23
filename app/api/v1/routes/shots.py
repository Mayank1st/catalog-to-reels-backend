from fastapi import APIRouter

from app.api.deps import Brand
from app.api.errors import errors
from app.schemas.shot import Comment, RedoStarted
from app.services import review

router = APIRouter(prefix="/shots", tags=["shots"])


@router.post("/{shot_id}/redo", status_code=202, response_model=RedoStarted, responses=errors(401, 404, 409))
def redo_shot(shot_id: int, body: Comment, brand: Brand):
    return review.redo(brand, shot_id, body.comment)
