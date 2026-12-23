from fastapi import APIRouter, UploadFile

from app.api.deps import CurrentBrandId, DbSession
from app.api.errors import error_responses
from app.schemas.catalog import CatalogResponse, ImportStartedResponse
from app.services import catalog as catalog_service

router = APIRouter(prefix="/catalog", tags=["catalog"])


@router.get("", response_model=CatalogResponse, responses=error_responses(401))
def get_catalog(brand_id: CurrentBrandId, db: DbSession):
    return catalog_service.get_catalog(db, brand_id)


@router.post(
    "/import/mock-shop",
    status_code=202,
    response_model=ImportStartedResponse,
    responses=error_responses(401, 409),
)
def import_mock_shop(brand_id: CurrentBrandId):
    return catalog_service.import_mock_shop(brand_id)


@router.post(
    "/import/csv",
    status_code=202,
    response_model=ImportStartedResponse,
    responses=error_responses(401, 409),
)
def import_csv(brand_id: CurrentBrandId, file: UploadFile):
    # One byte over the limit is enough to know that the file is too large
    data = file.file.read(catalog_service.MAX_FILE_BYTES + 1)
    return catalog_service.import_csv(brand_id, file.filename, data)
