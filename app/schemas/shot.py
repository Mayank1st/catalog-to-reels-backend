from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class CriticResultOut(BaseModel):
    id: str
    version: int
    attempt: int
    clip_kind: Literal["video", "cheap"]
    verdict: Literal["same", "changed", "unsure"] | None = Field(description="null: the critic did not answer")
    shape_ok: bool | None
    colour_ok: bool | None
    logo_text_ok: bool | None
    added_objects: list[str]
    issue: str | None
    checked_at: str
    frame_urls: list[str]


class ShotPlanOut(BaseModel):
    """The part of a shot that is shown just as it is stored."""
    model_config = ConfigDict(from_attributes=True)

    position: int
    version: int
    role: Literal["hook", "hero", "cta"]
    seconds: float
    on_screen_text: str
    voice_over: str
    cheap_motion: Literal["zoom_in", "zoom_out", "pan", "parallax"]
    motion_value: int | None
    drift_risk: int | None
    want: Literal["video", "cheap"] | None
    decision: Literal["video", "cheap"] | None
    decision_reason: str | None
    state: Literal["planned", "rendering", "checking", "done", "needs_person"]
    attempt: int
    retry_at: str | None
    note: str | None
    comment: str | None


class ShotOut(ShotPlanOut):
    id: str
    max_attempts: int
    start_seconds: int | float
    critic_results: list[CriticResultOut] = Field(description="Of every version of this shot, the oldest first")


class Comment(BaseModel):
    comment: Annotated[str, StringConstraints(strip_whitespace=True), Field(min_length=1, max_length=300)]


class RedoStarted(BaseModel):
    shot_id: str
    version: int
