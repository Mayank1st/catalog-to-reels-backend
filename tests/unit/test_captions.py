"""Words on screen: their times, and that nothing covers anything else."""
from types import SimpleNamespace

import pytest
from app.agents import director
from app.agents.schemas import ShotPlan
from app.media import captions, voice
from app.media.stage import W


def test_word_times_use_the_script_when_whisper_mishears():
    words = voice.match_words(["Foam", "cushioning"], [("foam", 0.1, 0.3), ("question", 0.3, 0.5), ("ing", 0.5, 1.1)])
    assert [w["word"] for w in words] == ["Foam", "cushioning"] and words[0]["start"] == 0.1 and words[1]["end"] == 1.1


def test_the_price_caption_follows_the_voice():
    heard = [("Boot,", 0.0, 0.5), ("200", 0.8, 1.2), ("Canadian", 1.2, 1.7), ("dollars.", 1.7, 2.1), ("Shop", 2.4, 2.6), ("now.", 2.6, 2.9)]
    words = voice.match_words(["Boot.", "CAD 200.", "Shop", "now."], heard)
    assert [w["start"] for w in words] == [0.0, 0.8, 2.4, 2.6]


@pytest.mark.parametrize("rank", [1, 2])
@pytest.mark.parametrize("name", ["Boot", "Soft Cotton Hoodie in Jam", "The Extraordinarily Comfortable Waterproof Boots"])  # 48 letters, the most
def test_name_price_and_caption_never_touch(name, rank):
    stage = SimpleNamespace(centred=rank == 2, ink="white", price_ink="black")
    cta = ShotPlan(role="cta", on_screen_text="Look", voice_over="Look.", motion_prompt="x", cheap_motion="pan", seconds=4)
    assert director.tidy(cta, {"price": "180.00", "currency": "CAD", "title": name + " for the Whole Family" * 3}).on_screen_text.startswith(name[:40])
    lines, _, top = captions._caption_box([*name.split(), "CAD 1,299.50.", "Shop", "now."], "cta")
    layer = captions._text_layer(stage, {"role": "cta", "on_screen_text": name}, "CAD 1,299.50", top)
    slide = 24  # the text starts this much lower
    assert layer.crop((0, round(top) - slide, W, round(top) + captions.STEP * len(lines) + 40)).getbbox() is None
