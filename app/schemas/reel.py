from typing import Literal

from pydantic import BaseModel

from app.schemas.catalog import ProductOut
from app.schemas.shot import ShotOut


class ReelOut(BaseModel):
    id: str
    rank: int
    reason: str
    state: Literal["queued", "making", "assembling", "ready", "needs_person", "approved", "rejected"]
    error: str | None
    product: ProductOut
    redoing: bool
    video_url: str | None
    download_url: str | None
    shots: list[ShotOut]


class Choice(BaseModel):
    decision: Literal["approved", "rejected"]


class Decided(BaseModel):
    state: Literal["approved", "rejected"]
