from fastapi import APIRouter

from app.api.deps import Brand, ReadDb
from app.api.errors import errors
from app.schemas.quota import Quota
from app.services import ledger

router = APIRouter(tags=["quota"])


@router.get("/quota", response_model=Quota, responses=errors(401))
def quota(brand: Brand, db: ReadDb):
    return ledger.quota(db)
