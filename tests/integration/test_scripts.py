"""The live scripts may spend one clip at most, and the first one's clip is used again by the second."""
import runpy
import sys

import pytest
import sql
from app import integrations
from app.core.config import settings
from app.integrations import fakes, video
from conftest import ROOT, provider_calls
from test_video_costs import CRASH

GREEDY = {"motion_value": 9, "drift_risk": 1, "want": "video", "reason": "Every shot matters."}


@pytest.fixture
def run(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    for name in ("video_shots_per_batch", "video_redos_per_batch"):
        monkeypatch.setattr(settings, name, getattr(settings, name))  # put back after the script changes it
    monkeypatch.setattr(fakes.text, "_budget", lambda facts: {"decisions": [{"shot_id": s["shot_id"], **GREEDY} for s in facts["shots"]]})
    monkeypatch.setattr(fakes.text, "drift_once", True)  # the critic fails the first video clip

    def go(name, *options):
        monkeypatch.setattr(sys, "argv", ["script", *options])
        sys.modules.pop("common", None)  # a new process would read the data folder again
        with pytest.raises(SystemExit) as e:
            runpy.run_path(str(ROOT / "scripts" / name))
        return e.value.code

    return go


@pytest.fixture
def live(monkeypatch):
    """Live mode with the fakes in place of the two services."""
    monkeypatch.setattr(settings, "ai_mode", "live")
    monkeypatch.setattr(integrations, "text_model", lambda mode, vision=False: fakes.text)
    monkeypatch.setattr(integrations, "video_model", lambda mode: fakes.video)
    monkeypatch.setattr(video, "Wan", lambda: fakes.video)


def test_one_reel_spends_one_clip_even_if_every_shot_asks_and_the_critic_fails_it(run):
    assert run("one_reel.py") == 0
    assert len(provider_calls("video")) == 1


def test_check_providers_spends_one_clip_even_if_it_fails(run, live):
    fakes.video.answers = [CRASH]
    assert run("check_providers.py") == 1
    assert len(provider_calls("video")) == 1


def test_one_reel_uses_the_clip_that_check_providers_made(run, live):
    assert run("check_providers.py") == 0
    assert run("one_reel.py") == 0
    assert len(provider_calls("video")) == 1
    assert sql.one("SELECT SUM(units) FROM ai_calls WHERE purpose LIKE 'video%'")[0] == settings.clip_units
    assert sql.one("SELECT decision_reason FROM shots WHERE role = 'hero'")[0].startswith("Reuses the clip")


def test_running_check_providers_again_keeps_its_clip(run, live):
    assert run("check_providers.py") == 0
    clip = settings.data_dir / "check" / "clip.mp4"
    saved = clip.read_bytes()
    assert run("check_providers.py") == 0
    assert len(provider_calls("video")) == 1 and clip.read_bytes() == saved
    assert run("check_providers.py", "new-clip") == 0
    assert len(provider_calls("video")) == 2
    saved, fakes.video.answers = clip.read_bytes(), [CRASH]
    assert run("check_providers.py", "new-clip") == 1
    assert clip.read_bytes() == saved  # a failed new clip leaves the old one
