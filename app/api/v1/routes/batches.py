from fastapi import APIRouter, Response

from app.api.deps import CurrentBrandId, DbSession
from app.api.errors import error_responses
from app.schemas.batch import (
    BatchResponse,
    RetryBatchResponse,
    RunTokenResponse,
    StartBatchRequest,
    StartBatchResponse,
)
from app.services import batch as batch_service

router = APIRouter(tags=["batches"])

SAME_BATCH = {
    200: {
        "model": StartBatchResponse,
        "description": "This form was sent before; it is the same batch",
    }
}


@router.get("/run-token", response_model=RunTokenResponse, responses=error_responses(401))
def get_run_token(brand_id: CurrentBrandId):
    return batch_service.create_run_token(brand_id)


@router.post(
    "/batches",
    status_code=201,
    response_model=StartBatchResponse,
    responses={**SAME_BATCH, **error_responses(401, 409)},
)
def start_batch(body: StartBatchRequest, brand_id: CurrentBrandId, response: Response):
    """The same form always leads to the same batch, however often or fast it is sent."""
    result = batch_service.start_batch(brand_id, body.run_token)
    if not result.created:
        response.status_code = 200
    return result


@router.post(
    "/batches/{batch_id}/retry",
    status_code=202,
    response_model=RetryBatchResponse,
    responses=error_responses(401, 404, 409),
)
def retry_batch(batch_id: int, brand_id: CurrentBrandId):
    return batch_service.retry_batch(brand_id, batch_id)


@router.get(
    "/batches/{batch_id}",
    response_model=BatchResponse,
    responses=error_responses(401, 404),
)
def get_batch(batch_id: str, brand_id: CurrentBrandId, db: DbSession):
    """`latest` works in place of an id."""
    return batch_service.get_batch(db, brand_id, batch_id)
