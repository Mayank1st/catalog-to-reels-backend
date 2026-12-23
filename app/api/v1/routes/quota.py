from fastapi import APIRouter

from app.api.deps import CurrentBrandId, DbSession
from app.api.errors import error_responses
from app.schemas.quota import QuotaResponse
from app.services import quota as quota_service

router = APIRouter(tags=["quota"])


@router.get("/quota", response_model=QuotaResponse, responses=error_responses(401))
def get_quota(brand_id: CurrentBrandId, db: DbSession):
    """The limits are shared by all brands. `brand_id` is here so that only a logged-in user sees them."""
    return quota_service.get_quota(db)
