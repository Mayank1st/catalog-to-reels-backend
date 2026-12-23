from typing import Literal

from pydantic import BaseModel

from app.schemas.reel import ReelResponse


class RunTokenResponse(BaseModel):
    run_token: str


class StartBatchRequest(BaseModel):
    run_token: str


class StartBatchResponse(BaseModel):
    batch_id: str
    created: bool


class RetryBatchResponse(BaseModel):
    state: Literal["planning"] = "planning"


class BatchResponse(BaseModel):
    id: str
    mode: Literal["fake", "live"]
    state: Literal["planning", "directing", "budgeting", "making", "review", "failed"]
    error: str | None
    started_at: str
    finished_at: str | None
    reels: list[ReelResponse]
