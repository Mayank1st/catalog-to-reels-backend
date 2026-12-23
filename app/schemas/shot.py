from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# Spaces at both ends are removed first, so a comment of only spaces is refused
CommentText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)
]


class RedoRequest(BaseModel):
    comment: CommentText


class RedoResponse(BaseModel):
    shot_id: str
    version: int


class CriticResultResponse(BaseModel):
    id: str
    version: int
    attempt: int
    clip_kind: Literal["video", "cheap"]
    verdict: Literal["same", "changed", "unsure"] | None = Field(
        description="null: the critic did not answer"
    )
    shape_ok: bool | None
    colour_ok: bool | None
    logo_text_ok: bool | None
    added_objects: list[str]
    issue: str | None
    checked_at: str
    frame_urls: list[str]


class ShotColumns(BaseModel):
    """The columns of a shot that are shown exactly as they are stored."""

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


class ShotResponse(ShotColumns):
    id: str
    max_attempts: int
    start_seconds: int | float
    critic_results: list[CriticResultResponse] = Field(
        description="Of every version of this shot, the oldest first"
    )
