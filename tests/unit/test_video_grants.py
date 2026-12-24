"""Which shots get a video clip: the best scores, and at most one clip for each reel."""
from app.agents.schemas import Decision
from app.models import Shot
from app.services.video_grants import _decide, _rank_shots_that_want_video

CLIP_LIMIT = 3


def make_shots() -> list[Shot]:
    """Five reels with three shots each. Shot 1 to 3 are in reel 1, shot 4 to 6 in reel 2, and so on."""
    return [Shot(id=number, reel_id=(number - 1) // 3 + 1) for number in range(1, 16)]


def get_winners(scores: dict[int, tuple[int, int]]) -> list[int]:
    """`scores` has the motion value and the drift risk of each shot that asks for video."""
    shots = make_shots()
    decisions = []
    for shot in shots:
        motion_value, drift_risk = scores.get(shot.id, (0, 0))
        decisions.append(
            Decision(
                shot_id=shot.id,
                motion_value=motion_value,
                drift_risk=drift_risk,
                want="video" if shot.id in scores else "cheap",
                reason="Because of a test.",
            )
        )
    ranking = _rank_shots_that_want_video(shots, decisions)
    return [
        decision.shot_id
        for decision in decisions
        if _decide(decision, ranking, CLIP_LIMIT)[0] == "video"
    ]


def test_the_best_three_scores_win():
    assert get_winners({2: (6, 5), 5: (9, 2), 8: (8, 3), 11: (7, 4)}) == [5, 8, 11]


def test_with_equal_scores_the_higher_ranked_product_wins():
    assert get_winners({2: (8, 3), 5: (8, 3), 8: (8, 3), 11: (8, 3)}) == [2, 5, 8]


def test_one_reel_cannot_take_all_clips():
    eleven_equal_shots = {number: (8, 3) for number in range(1, 12)}
    assert get_winners(eleven_equal_shots) == [1, 4, 7]


def test_a_reel_gives_its_clip_to_its_best_shot():
    assert get_winners({1: (6, 4), 2: (9, 2), 3: (7, 4)}) == [2]


def test_the_best_two_get_a_clip_whatever_their_score():
    """Seen live on 2026-12-24: all three wishes scored below 0, and the batch had no real video."""
    assert get_winners({2: (2, 3), 5: (4, 6), 8: (3, 7)}) == [2, 5]


def test_the_third_clip_needs_a_value_above_its_risk():
    assert get_winners({2: (6, 3), 5: (5, 5), 8: (7, 8)}) == [2, 5]
    assert get_winners({2: (6, 3), 5: (5, 4), 8: (8, 7)}) == [2, 5, 8]


def test_a_shot_that_did_not_ask_never_gets_a_clip():
    assert get_winners({2: (3, 6)}) == [2]
