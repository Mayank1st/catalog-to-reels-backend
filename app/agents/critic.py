"""Compares a finished clip with the real product photo."""
from pathlib import Path

from app.agents.base import Call, Question, ask
from app.agents.prompts import CRITIC
from app.agents.schemas import Verdict
from app.media import frames as media_frames


def check_clip(
    mode: str,
    call: Call,
    product_title: str,
    clip_kind: str,
    role: str,
    photo: Path,
    frames: list[Path],
) -> Verdict:
    framing = "whole product"
    if role == "hook":
        framing = "close-up"

    # The model takes few pictures at once, so the five frames are put side by side in one
    frames_picture = media_frames.contact_sheet(frames)
    question = Question(
        purpose="critic",
        rules=CRITIC,
        facts={"product": product_title, "clip_kind": clip_kind, "framing": framing},
        images=[photo, frames_picture],
        answer_type=Verdict,
        max_answer_tokens=500,
    )
    verdict = ask(mode, call, question)

    # The model may say "same" and still fail one of the checks. The failed check counts more
    if verdict.verdict == "same" and not verdict.passed:
        verdict.verdict = "changed"
    return verdict
