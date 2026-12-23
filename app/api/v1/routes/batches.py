from fastapi import APIRouter, Response

from app.api.deps import Brand, ReadDb
from app.api.errors import errors
from app.schemas.batch import BatchOut, BatchRetried, BatchStarted, RunToken
from app.services import batch

router = APIRouter(tags=["batches"])


@router.get("/run-token", response_model=RunToken, responses=errors(401))
def run_token(brand: Brand):
    return batch.run_token(brand)


@router.post("/batches", status_code=201, response_model=BatchStarted,
             responses={200: {"model": BatchStarted, "description": "This form was sent before; it is the same batch"}, **errors(401, 409)})
def start_batch(body: RunToken, brand: Brand, response: Response):
    """The same form always leads to the same batch, however often or fast it is sent."""
    started = batch.start(brand, body.run_token)
    if not started.created:
        response.status_code = 200
    return started


@router.post("/batches/{batch_id}/retry", status_code=202, response_model=BatchRetried, responses=errors(401, 404, 409))
def retry_batch(batch_id: int, brand: Brand):
    return batch.retry(brand, batch_id)


@router.get("/batches/{batch_id}", response_model=BatchOut, responses=errors(401, 404))
def get_batch(batch_id: str, brand: Brand, db: ReadDb):
    """`latest` works in place of an id."""
    return batch.view(db, brand, batch_id)
