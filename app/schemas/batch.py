from typing import Literal

from pydantic import BaseModel

from app.schemas.reel import ReelOut


class RunToken(BaseModel):
    run_token: str


class BatchStarted(BaseModel):
    batch_id: str
    created: bool


class BatchRetried(BaseModel):
    state: Literal["planning"] = "planning"


class BatchOut(BaseModel):
    id: str
    mode: Literal["fake", "live"]
    state: Literal["planning", "directing", "budgeting", "making", "review", "failed"]
    error: str | None
    started_at: str
    finished_at: str | None
    reels: list[ReelOut]
