from fastapi import APIRouter, UploadFile

from app.api.deps import Brand, ReadDb
from app.api.errors import errors
from app.schemas.catalog import Catalog, ImportStarted
from app.services import catalog

router = APIRouter(prefix="/catalog", tags=["catalog"])


@router.get("", response_model=Catalog, responses=errors(401))
def get_catalog(brand: Brand, db: ReadDb):
    return catalog.view(db, brand)


@router.post("/import/mock-shop", status_code=202, response_model=ImportStarted, responses=errors(401, 409))
def import_mock_shop(brand: Brand):
    return catalog.import_mock_shop(brand)


@router.post("/import/csv", status_code=202, response_model=ImportStarted, responses=errors(401, 409))
def import_csv(brand: Brand, file: UploadFile):
    return catalog.import_csv(brand, file.filename, file.file.read(catalog.MAX_FILE + 1))
