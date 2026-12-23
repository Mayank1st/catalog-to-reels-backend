from typing import Literal

from pydantic import BaseModel

from app.schemas.catalog import ProductResponse
from app.schemas.shot import ShotResponse


class ReelResponse(BaseModel):
    id: str
    rank: int
    reason: str
    state: Literal[
        "queued", "making", "assembling", "ready", "needs_person", "approved", "rejected"
    ]
    error: str | None
    product: ProductResponse
    redoing: bool
    video_url: str | None
    download_url: str | None
    shots: list[ShotResponse]


class DecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]


class DecisionResponse(BaseModel):
    state: Literal["approved", "rejected"]


class VideoQuery(BaseModel):
    """What can follow the `?` in a video's address."""

    download: bool = False
