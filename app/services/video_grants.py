"""Decides which shots get a real video clip. The budget agent only gives scores; this code spends.

Best score first (motion value minus drift risk), until the batch limit or today's free units run out.
A reel gets at most one clip, so one product can never take them all.
The best 2 reels get a clip whatever their score, because the agent's numbers change from run to run
and a batch needs some real video. The critic still checks every clip. The third needs a score above 0.
"""
from typing import Sequence

from app.agents.schemas import Decision
from app.core.config import settings
from app.db.session import write
from app.models import Shot
from app.repositories import base as base_repository


def grant_video(shots: Sequence[Shot], decisions: list[Decision], units_left: float) -> None:
    """Save for every shot: the agent's scores, video or cheap motion, and why."""
    ranking = _rank_shots_that_want_video(shots, decisions)
    clips_left_today = int(units_left // settings.clip_units)
    clip_limit = min(settings.video_shots_per_batch, clips_left_today)

    brand_id = shots[0].brand_id
    with write() as db:
        for decision in decisions:
            granted, reason = _decide(decision, ranking, clip_limit)
            base_repository.update_row(
                db,
                Shot,
                brand_id,
                decision.shot_id,
                motion_value=decision.motion_value,
                drift_risk=decision.drift_risk,
                want=decision.want,
                decision=granted,
                decision_reason=reason,
            )


def _rank_shots_that_want_video(shots: Sequence[Shot], decisions: list[Decision]) -> list[int]:
    """Shot ids, the best score first, and only the best shot of each reel.

    With equal scores, the shot of the higher-ranked product wins.
    """
    decision_by_shot_id = {decision.shot_id: decision for decision in decisions}
    scored_shots = []
    for order, shot in enumerate(shots):  # the shots come in the order of the product ranks
        decision = decision_by_shot_id[shot.id]
        if decision.want == "video":
            score = decision.motion_value - decision.drift_risk
            scored_shots.append((-score, order, shot))  # minus: the highest score sorts first
    scored_shots.sort()

    ranking = []
    reels_in_ranking = set()
    for _, _, shot in scored_shots:
        if shot.reel_id not in reels_in_ranking:
            ranking.append(shot.id)
            reels_in_ranking.add(shot.reel_id)
    return ranking


def _decide(decision: Decision, ranking: list[int], clip_limit: int) -> tuple[str, str]:
    """Return ("video" or "cheap", the reason shown on the screen)."""
    if decision.want == "cheap":
        return "cheap", decision.reason

    if decision.shot_id not in ranking:
        return "cheap", (
            "Asked for video, but another shot of this reel won, and a reel gets at most 1 clip. "
            f"{decision.reason}"
        )

    place = ranking.index(decision.shot_id) + 1
    place_text = _make_ordinal(place)
    is_sure_of_a_clip = place <= settings.sure_video_shots_per_batch
    if decision.motion_value <= decision.drift_risk and not is_sure_of_a_clip:
        return "cheap", (
            "Asked for video, but the risk of changing the product is not worth it. "
            f"{decision.reason}"
        )

    if place <= clip_limit:
        return "video", (
            f"Ranked {place_text} of {len(ranking)} reels that asked for video. {decision.reason}"
        )
    if clip_limit < settings.video_shots_per_batch:
        return "cheap", (
            f"Ranked {place_text}, but today's free video clips left: {clip_limit}. {decision.reason}"
        )
    return "cheap", (
        f"Ranked {place_text}; the limit is {clip_limit} video shots. {decision.reason}"
    )


def _make_ordinal(number: int) -> str:
    """1 becomes "1st". There are at most 15 shots, so 21st and higher never happen."""
    endings = {1: "st", 2: "nd", 3: "rd"}
    return f"{number}{endings.get(number, 'th')}"
