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

from common import CLIP, PHOTO, PRODUCT, config, scope

from backend import agents, providers, render
from backend.catalog import card, cut_out
from backend.ledger import CallFailed, call

if config.MODE != "live":
    sys.exit("Set AI_MODE=live and both keys in .env first.")
folder = CLIP.parent
folder.mkdir(exist_ok=True)
work = folder / "photo.jpg"
work.write_bytes(PHOTO.read_bytes())
stage = render.Stage(cut_out(work) or card(work), "hero")
try:
    render.cheap_clip(stage, "zoom_in", 3.5, folder / "unchanged.mp4")
    frames = render.critic_frames(folder / "unchanged.mp4", folder / "frames")
    verdict = agents.criticise("live", scope("check-vision"), PRODUCT["title"], "cheap", "hero", PHOTO, frames)
    print(f"OK vision ({config.VISION_MODEL}): an unchanged product was judged {verdict.verdict!r}")
    print(f"   Groq says {providers.Text.left or 'nothing about'} tokens are left this minute. If that is more than 4000, it counts pictures by size as we do:"
          "\n   set VISION_TOKENS_PER_MINUTE=7800 in .env, and a batch takes about 10 minutes instead of 18.")
    shot = {"shot_id": 1, "product_rank": 1, "product": PRODUCT["title"], "description": PRODUCT["description"], "tags": PRODUCT["tags"], "role": "hero",
            "on_screen_text": "Comfortable fit", "motion_prompt": "Slow push-in, the shoes stay still.", "cheap_motion": "zoom_in"}
    decision = agents.budget("live", scope("check-text"), [shot], config.VIDEO_UNITS_PER_DAY)[0]
    print(f"OK text ({config.TEXT_MODEL}): {decision.reason}")
except CallFailed as e:
    sys.exit(f"FAILED groq: {e}\nNo video clip was spent.")
ok = True
if "groq" in sys.argv:
    pass
elif CLIP.exists() and "new-clip" not in sys.argv:
    print(f"OK huggingface: keeping the clip already saved at {CLIP}. No clip spent. To spend one more, add: new-clip")
else:
    wan = providers.Wan()
    render.video_still(stage, folder / "still.jpg")

    def make(job):
        wan.generate(folder / "still.jpg", "Slow push-in, soft light moves across the shoes, the shoes stay still, empty studio.", 7, CLIP, job)
        return {"seconds": render.probe(CLIP)}, None

    try:
        result = call(scope("check"), "video", wan.provider, wan.model, config.CLIP_UNITS, wan.limits, make, scarce=True)
        print(f"OK huggingface: {result['seconds']} s clip at {CLIP}")
    except CallFailed as e:
        ok = False
        print("FAILED huggingface:", e)
sys.exit(0 if ok else 1)
