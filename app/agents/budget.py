"""Scores every shot and says which ones it would give real video. Code does the granting (services/progress.py)."""
from app.agents import base
from app.agents.base import Call
from app.agents.prompts import BUDGET
from app.agents.schemas import Decision, Decisions
from app.core.config import settings


def score(mode: str, call: Call, shots: list[dict], units_left: float) -> list[Decision]:
    def check(a: Decisions):
        base.need(sorted(d.shot_id for d in a.decisions) == sorted(s["shot_id"] for s in shots), "not one decision per shot")
        base.need(sum(d.want == "video" for d in a.decisions) >= min(3, len(shots) // 3), "too few shots ask for video")

    facts = {"shots": shots, "video_units_left": units_left, "units_per_clip": settings.clip_units,
             "max_video_shots": settings.video_shots_per_batch}
    facts, _ = base.fit(mode, BUDGET, facts, "shots", Decisions, 2500)
    return base.ask(mode, call, "budget", BUDGET, facts, [], Decisions, 2500, check).decisions
