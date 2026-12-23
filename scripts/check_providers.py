"""M0: your two keys, the riskiest part first. Needs AI_MODE=live in .env.

1. Groq's vision model: the critic compares two pictures and answers in the critic's schema
2. Groq's text model: the budget agent scores one shot
3. Hugging Face: one video clip, only if 1 and 2 worked. At most 1 of the 6 daily clips: a try that cost nothing is repeated, one that
   may have cost something is not. The clip is kept: running this again, or one_reel.py, reuses it.

    python scripts/check_providers.py            all three
    python scripts/check_providers.py groq       1 and 2 only, no video clip used
    python scripts/check_providers.py new-clip   all three, and spends another clip even if one is saved
"""
import sys

from common import CLIP, PHOTO, PRODUCT, caller, settings

from app.agents import budget, critic
from app.core.exceptions import CallFailed
from app.integrations import llm, video
from app.media import cutout, ffmpeg, frames
from app.media.stage import Stage

if settings.ai_mode != "live":
    sys.exit("Set AI_MODE=live and both keys in .env first.")
folder = CLIP.parent
folder.mkdir(exist_ok=True)
work = folder / "photo.jpg"
work.write_bytes(PHOTO.read_bytes())
stage = Stage(cutout.cut_out(work) or cutout.card(work), "hero")
try:
    frames.cheap_clip(stage, "zoom_in", 3.5, folder / "unchanged.mp4")
    pictures = frames.critic_frames(folder / "unchanged.mp4", folder / "frames")
    verdict = critic.criticise("live", caller("check-vision"), PRODUCT["title"], "cheap", "hero", PHOTO, pictures)
    print(f"OK vision ({settings.vision_model}): an unchanged product was judged {verdict.verdict!r}")
    print(f"   Groq says {llm.Text.left or 'nothing about'} tokens are left this minute. If that is more than 4000, it counts pictures by size as we do:"
          "\n   set VISION_TOKENS_PER_MINUTE=7800 in .env, and a batch takes about 10 minutes instead of 18.")
    shot = {"shot_id": 1, "product_rank": 1, "product": PRODUCT["title"], "description": PRODUCT["description"], "tags": PRODUCT["tags"], "role": "hero",
            "on_screen_text": "Comfortable fit", "motion_prompt": "Slow push-in, the shoes stay still.", "cheap_motion": "zoom_in"}
    decision = budget.score("live", caller("check-text"), [shot], settings.video_units_per_day)[0]
    print(f"OK text ({settings.text_model}): {decision.reason}")
except CallFailed as e:
    sys.exit(f"FAILED groq: {e}\nNo video clip was spent.")
ok = True
if "groq" in sys.argv:
    pass
elif CLIP.exists() and "new-clip" not in sys.argv:
    print(f"OK huggingface: keeping the clip already saved at {CLIP}. No clip spent. To spend one more, add: new-clip")
else:
    wan = video.Wan()
    frames.video_still(stage, folder / "still.jpg")

    def make(job):
        wan.generate(folder / "still.jpg", "Slow push-in, soft light moves across the shoes, the shoes stay still, empty studio.", 7, CLIP, job)
        return {"seconds": ffmpeg.probe(CLIP)}, None

    try:
        result = caller("check")("video", wan.provider, wan.model, settings.clip_units, wan.limits, make, scarce=True)
        print(f"OK huggingface: {result['seconds']} s clip at {CLIP}")
    except CallFailed as e:
        ok = False
        print("FAILED huggingface:", e)
sys.exit(0 if ok else 1)
