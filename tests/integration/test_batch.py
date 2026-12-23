"""P2 to P4: what one whole batch holds."""
from app.core.money import money
from conftest import finished, start


def test_captions_and_price_tag_show_the_same_price(a):
    for r in finished(a, start(a))["reels"]:
        assert r["shots"][2]["voice_over"].endswith(money(r["product"]["currency"], r["product"]["price"]) + ". Shop now.")


def test_a_batch_has_5_reasoned_picks_and_15_reasoned_decisions(a):
    batch = finished(a, start(a))
    assert [r["rank"] for r in batch["reels"]] == [1, 2, 3, 4, 5] and all(r["reason"] for r in batch["reels"])
    assert len({r["product"]["photo_url"].split("v=")[1] for r in batch["reels"]}) == 5
    for r in batch["reels"]:
        assert [s["role"] for s in r["shots"]] == ["hook", "hero", "cta"]
        assert 10 <= sum(s["seconds"] for s in r["shots"]) <= 15
    shots = [s for r in batch["reels"] for s in r["shots"]]
    assert len(shots) == 15 and all(s["decision_reason"] for s in shots)
    assert [r["shots"][1]["decision"] for r in batch["reels"]] == ["video", "video", "video", "cheap", "cheap"]
    assert "Ranked 4th; the limit is 3" in batch["reels"][3]["shots"][1]["decision_reason"]
