"""Checks your two keys, the riskiest part first. Needs AI_MODE=live in .env.

1. Groq's vision model: the critic compares two pictures
2. Groq's text model: the budget agent scores one shot
3. Hugging Face: one video clip, only if 1 and 2 worked

At most 1 of the 6 daily clips is used. The clip is kept: running this again, or one_reel.py, uses
the same one.

    python scripts/check_providers.py            all three
    python scripts/check_providers.py groq       1 and 2 only, no video clip used
    python scripts/check_providers.py new-clip   all three, and makes a new clip even if one is saved
"""
import sys

from common import CLIP, PHOTO, PRODUCT, get_script_brand_id, make_script_caller, make_target, settings

from app.agents import budget, critic
from app.core.exceptions import CallFailed
from app.integrations import llm, video
from app.media import cutout, ffmpeg, frames
from app.media.stage import Stage
from app.schemas.ai_call import CallRequest
from app.services import ledger

FOLDER = CLIP.parent


def make_stage() -> Stage:
    photo = FOLDER / "photo.jpg"
    photo.write_bytes(PHOTO.read_bytes())
    picture = cutout.cut_out(photo)
    if picture is None:
        picture = cutout.card(photo)
    return Stage(picture, "hero")


def check_vision_model(stage: Stage) -> None:
    clip = FOLDER / "unchanged.mp4"
    frames.cheap_clip(stage, "zoom_in", 3.5, clip)
    verdict = critic.check_clip(
        "live",
        make_script_caller("check-vision"),
        product_title=PRODUCT["title"],
        clip_kind="cheap",
        role="hero",
        photo=PHOTO,
        frames=frames.critic_frames(clip, FOLDER / "frames"),
    )
    print(f"OK vision ({settings.vision_model}): an unchanged product was judged {verdict.verdict!r}")
    print(f"   Groq says {llm.Text.left or 'nothing about'} tokens are left this minute.")
    print("   If that is more than 4000, it counts pictures by size as we do: set")
    print("   VISION_TOKENS_PER_MINUTE=7800 in .env, and a batch takes about 10 minutes instead of 18.")


def check_text_model() -> None:
    shot = {
        "shot_id": 1,
        "product_rank": 1,
        "product": PRODUCT["title"],
        "description": PRODUCT["description"],
        "tags": PRODUCT["tags"],
        "role": "hero",
        "on_screen_text": "Comfortable fit",
        "motion_prompt": "Slow push-in, the shoes stay still.",
        "cheap_motion": "zoom_in",
    }
    call = make_script_caller("check-text")
    decisions = budget.score_shots("live", call, [shot], settings.video_units_per_day)
    print(f"OK text ({settings.text_model}): {decisions[0].reason}")


def check_video_model(stage: Stage) -> None:
    video_model = video.Wan()
    still = FOLDER / "still.jpg"
    frames.video_still(stage, still)
    prompt = (
        "Slow push-in, soft light moves across the shoes, the shoes stay still, empty studio."
    )

    def generate(job: ledger.Job):
        video_model.generate(still, prompt, 7, CLIP, job)
        return {"seconds": ffmpeg.probe(CLIP)}, None

    request = CallRequest(
        brand_id=get_script_brand_id(),
        batch_id=0,
        target=make_target("check"),
        purpose="video",
        provider=video_model.provider,
        model=video_model.model,
        units=settings.clip_units,
        limits=video_model.limits,
        scarce=True,
    )
    result = ledger.call_with_budget(request, generate)
    print(f"OK huggingface: {result['seconds']} s clip at {CLIP}")


def main() -> int:
    """Returns 0 if everything worked, 1 if not."""
    if settings.ai_mode != "live":
        print("Set AI_MODE=live and both keys in .env first.")
        return 1
    options = sys.argv[1:]
    FOLDER.mkdir(exist_ok=True)
    stage = make_stage()

    try:
        check_vision_model(stage)
        check_text_model()
    except CallFailed as error:
        print(f"FAILED groq: {error}\nNo video clip was spent.")
        return 1

    if "groq" in options:
        return 0
    if CLIP.exists() and "new-clip" not in options:
        print(f"OK huggingface: keeping the clip already saved at {CLIP}. No clip spent.")
        print("   To spend one more, add: new-clip")
        return 0
    try:
        check_video_model(stage)
    except CallFailed as error:
        print("FAILED huggingface:", error)
        return 1
    return 0


sys.exit(main())
