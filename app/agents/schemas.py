"""What each agent may answer. Pydantic checks every answer before any code acts on it."""
from typing import Annotated, Literal

from pydantic import BaseModel, Field

Score = Annotated[int, Field(ge=0, le=10)]
Move = Literal["zoom_in", "zoom_out", "pan", "parallax"]


class Pick(BaseModel):
    product_id: int
    rank: int
    reason: str = Field(min_length=1, max_length=240)


class Picks(BaseModel):
    picks: list[Pick] = Field(min_length=5, max_length=5)


class ShotPlan(BaseModel):
    role: Literal["hook", "hero", "cta"]
    on_screen_text: str = Field(min_length=1)
    voice_over: str = Field(min_length=1)
    motion_prompt: str = Field(min_length=1)
    cheap_motion: Move
    seconds: float = Field(ge=3, le=5)


class ReelPlan(BaseModel):
    shots: list[ShotPlan] = Field(min_length=3, max_length=3)


class Decision(BaseModel):
    shot_id: int
    motion_value: Score
    drift_risk: Score
    want: Literal["video", "cheap"]
    reason: str = Field(min_length=1, max_length=300)


class Decisions(BaseModel):
    decisions: list[Decision]


class Verdict(BaseModel):
    # The model writes its answer in this order. Counting first makes it look at every frame
    items_in_photo: int
    items_in_frames: list[int]
    verdict: Literal["same", "changed", "unsure"]
    shape_ok: bool
    colour_ok: bool
    logo_text_ok: bool
    added_objects: list[str]
    issue: str | None

    @property
    def passed(self) -> bool:
        """Every check must hold. One failed check is enough to fail the clip."""
        return (
            self.verdict == "same"
            and self.shape_ok
            and self.colour_ok
            and self.logo_text_ok
            and not self.added_objects
        )
