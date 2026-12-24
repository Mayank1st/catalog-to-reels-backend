"""Scores every shot and says which ones it would give real video.

It only gives scores. services/video_grants.py decides and spends.
"""
from app.agents.base import Call, Question, ask, require, shorten_to_fit
from app.agents.prompts import BUDGET
from app.agents.schemas import Decision, Decisions
from app.core.config import settings


def score_shots(mode: str, call: Call, shots: list[dict], units_left: float) -> list[Decision]:
    question = Question(
        purpose="budget",
        rules=BUDGET,
        facts={
            "shots": shots,
            "video_units_left": units_left,
            "units_per_clip": settings.clip_units,
            "max_video_shots": settings.video_shots_per_batch,
        },
        answer_type=Decisions,
        max_answer_tokens=2500,
    )
    shorten_to_fit(mode, question, "shots")

    def check_answer(answer: Decisions) -> None:
        _check_decisions(answer, shots)

    return ask(mode, call, question, check_answer).decisions


def _check_decisions(answer: Decisions, shots: list[dict]) -> None:
    answered_ids = sorted(decision.shot_id for decision in answer.decisions)
    expected_ids = sorted(shot["shot_id"] for shot in shots)
    require(answered_ids == expected_ids, "not one decision per shot")

    # A product gets at most one clip, so 3 clips need 3 products
    rank_by_shot_id = {shot["shot_id"]: shot["product_rank"] for shot in shots}
    all_products = set(rank_by_shot_id.values())
    products_that_want_video = {
        rank_by_shot_id[decision.shot_id]
        for decision in answer.decisions
        if decision.want == "video"
    }
    # check_providers.py asks about a single shot, and that one may well be "cheap"
    fewest = min(3, len(all_products), len(shots) // 3)
    require(len(products_that_want_video) >= fewest, "too few products ask for video")
