"""Everything outside this machine, and the fakes that stand in for it.

`mode` is saved with each batch, so a batch that started in fake mode stays fake after a switch to live.
"""
from app.integrations import fakes, llm, video


def text_model(mode: str, vision: bool = False):
    if mode == "live":
        return llm.Text(vision)
    return fakes.text


def video_model(mode: str):
    if mode == "live":
        return video.Wan()
    return fakes.video
