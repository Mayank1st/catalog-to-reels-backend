"""Rule 6: the real critic on three clips that must fail and one that must pass.

Saves the frames and the answers in evidence/critic. Needs AI_MODE=live and GROQ_API_KEY in .env.
Uses 4 Groq requests and no video clip.
"""
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from common import PHOTO, PRODUCT, ROOT, make_script_caller, settings
from PIL import Image

from app.agents import critic
from app.core.exceptions import CallFailed
from app.media import cutout, frames
from app.media.stage import Stage

WORK_FOLDER = settings.data_dir / "critic_example"
EVIDENCE_FOLDER = ROOT / "evidence" / "critic"


@dataclass
class Case:
    name: str
    product_title: str
    photo: Path
    clip: Path
    clip_kind: str
    should_pass: bool


def make_cases() -> list[Case]:
    photo = WORK_FOLDER / "photo.jpg"
    photo.write_bytes(PHOTO.read_bytes())
    product = cutout.cut_out(photo)
    if product is None:
        product = cutout.card(photo)

    # The real clip was made from the High Top Sneakers, so it is compared with that photo
    hand = Case(
        name="hand appears (real Wan clip)",
        product_title="High Top Sneakers",
        photo=ROOT / "fixtures" / "photos" / "high-top-sneakers.jpg",
        clip=ROOT / "fixtures" / "wan_real_clip_with_hand.mp4",
        clip_kind="video",
        should_pass=False,
    )
    # The other real clip starts well. Then one shoe leaves the picture and the other fades
    disappears = Case(
        name="one shoe disappears (real Wan clip)",
        product_title=PRODUCT["title"],
        photo=PHOTO,
        clip=ROOT / "fixtures" / "wan_real_clip_shoe_disappears.mp4",
        clip_kind="video",
        should_pass=False,
    )
    recoloured = Case(
        name="product recoloured on purpose",
        product_title=PRODUCT["title"],
        photo=photo,
        clip=make_clip("recoloured", swap_red_and_green(product)),
        clip_kind="cheap",
        should_pass=False,
    )
    unchanged = Case(
        name="unchanged product",
        product_title=PRODUCT["title"],
        photo=photo,
        clip=make_clip("unchanged", product),
        clip_kind="cheap",
        should_pass=True,
    )
    return [hand, disappears, recoloured, unchanged]


def make_clip(name: str, picture: Path) -> Path:
    clip = WORK_FOLDER / f"{name}.mp4"
    frames.cheap_clip(Stage(picture, "hero"), "zoom_in", 3.5, clip)
    return clip


def swap_red_and_green(picture: Path) -> Path:
    red, green, blue, alpha = Image.open(picture).convert("RGBA").split()
    path = WORK_FOLDER / "recoloured.png"
    Image.merge("RGBA", (green, red, blue, alpha)).save(path)
    return path


def run_case(number: int, case: Case) -> dict:
    clip_frames = frames.critic_frames(case.clip, EVIDENCE_FOLDER / f"case{number}")
    try:
        verdict = critic.check_clip(
            "live",
            make_script_caller(f"critic{number}"),
            product_title=case.product_title,
            clip_kind=case.clip_kind,
            role="hero",
            photo=case.photo,
            frames=clip_frames,
        )
        passed = verdict.passed
        answer = verdict.model_dump()
    except CallFailed as error:  # keep the other cases, and never count this one as right
        passed = None
        answer = {"error": str(error)}

    if passed is None:
        outcome = "NO ANSWER"
    elif passed == case.should_pass:
        outcome = "OK"
    else:
        outcome = "WRONG"
    print(outcome, case.name, "->", answer)
    return {
        "case": case.name,
        "should_pass": case.should_pass,
        "passed": passed,
        "answer": answer,
    }


def main() -> int:
    if settings.ai_mode != "live":
        print("The fake critic compares nothing, so it proves nothing.")
        print("Set AI_MODE=live and GROQ_API_KEY in .env first.")
        return 1

    WORK_FOLDER.mkdir(parents=True, exist_ok=True)
    results = []
    for number, case in enumerate(make_cases(), start=1):
        results.append(run_case(number, case))

    report = {"model": settings.vision_model, "results": results}
    (EVIDENCE_FOLDER / "result.json").write_text(json.dumps(report, indent=2))

    all_right = all(result["passed"] == result["should_pass"] for result in results)
    return 0 if all_right else 1


sys.exit(main())
