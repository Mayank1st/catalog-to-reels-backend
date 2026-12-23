"""Compares a finished clip with the real product photo."""
from pathlib import Path

from app.agents import base
from app.agents.base import Call
from app.agents.prompts import CRITIC
from app.agents.schemas import Verdict
from app.media import frames as media_frames


def criticise(mode: str, call: Call, title: str, kind: str, role: str, photo: Path, frames: list[Path]) -> Verdict:
    facts = {"product": title, "clip_kind": kind, "framing": "close-up" if role == "hook" else "whole product"}
    v = base.ask(mode, call, "critic", CRITIC, facts, [photo, media_frames.contact_sheet(frames)], Verdict, 500)
    if v.verdict == "same" and not v.passed:
        v.verdict = "changed"  # a failed check outweighs the summary word
    return v
