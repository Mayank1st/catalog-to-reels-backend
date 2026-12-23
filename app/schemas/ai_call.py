from pydantic import BaseModel

from app.integrations.base import Limits


class CallRequest(BaseModel):
    """Everything the ledger needs to know about one AI call."""

    # Whom the call is for. Together with the attempt number, this is the duplicate key
    brand_id: int
    batch_id: int
    target: str  # for example "shot:12:clip1"
    run: int = 1  # goes up when a person retries a failed batch
    shot_id: int | None = None

    # What is called, and what it costs
    purpose: str  # for example "planner" or "video"
    provider: str
    model: str
    units: float
    limits: Limits

    # Extra rules, used for video
    batch_cap: float | None = None  # the most units this purpose may use in one batch
    keep_promised_clips: bool = False  # leave room for shots that were granted video but have not used it yet
    scarce: bool = False  # once units are spent, do not try again
