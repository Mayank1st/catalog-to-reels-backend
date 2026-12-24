"""How many products the budget agent must ask video for, before code accepts its answer."""
import pytest

from app.agents.budget import _check_decisions
from app.agents.schemas import Decision, Decisions
from app.core.exceptions import BadResponse


def check(shot_count: int, shots_that_want_video: list[int]) -> None:
    """Shots 1 to 3 belong to product 1, shots 4 to 6 to product 2, and so on."""
    shots = []
    decisions = []
    for shot_id in range(1, shot_count + 1):
        shots.append({"shot_id": shot_id, "product_rank": (shot_id - 1) // 3 + 1})
        want = "video" if shot_id in shots_that_want_video else "cheap"
        decisions.append(
            Decision(shot_id=shot_id, motion_value=8, drift_risk=3, want=want, reason="A test.")
        )
    _check_decisions(Decisions(decisions=decisions), shots)


def test_three_products_are_enough():
    check(15, [2, 5, 8])


def test_three_shots_of_one_product_are_not_enough():
    with pytest.raises(BadResponse, match="too few products"):
        check(15, [1, 2, 3])


def test_a_single_shot_may_be_cheap():
    check(1, [])
