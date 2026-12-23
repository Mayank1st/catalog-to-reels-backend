"""Everything outside this machine, and the stand-ins for it. `mode` belongs to the batch, so a fake batch stays fake after a switch to live."""
from app.integrations import fakes, llm, video


def text_model(mode: str, vision: bool = False):
    return llm.Text(vision) if mode == "live" else fakes.text


def video_model(mode: str):
    return video.Wan() if mode == "live" else fakes.video
