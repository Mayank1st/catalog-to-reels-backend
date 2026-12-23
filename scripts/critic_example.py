"""R6: the real critic on two clips that must fail and one that must pass. Saves frames and answers to evidence/.

Needs AI_MODE=live and GROQ_API_KEY in .env. Uses 3 Groq requests and no video clip.
"""
import json
import sys

from common import PHOTO, PRODUCT, ROOT, caller, settings
from PIL import Image

from app.agents import critic
from app.core.exceptions import CallFailed
from app.media import cutout, frames
from app.media.stage import Stage

if settings.ai_mode != "live":
    sys.exit("The fake critic compares nothing, so it proves nothing. Set AI_MODE=live and GROQ_API_KEY in .env first.")

work = settings.data_dir / "critic_example"
work.mkdir(parents=True, exist_ok=True)
photo = work / "photo.jpg"
photo.write_bytes(PHOTO.read_bytes())
product = cutout.cut_out(photo) or cutout.card(photo)


def clip(name: str, picture):
    out = work / f"{name}.mp4"
    frames.cheap_clip(Stage(picture, "hero"), "zoom_in", 3.5, out)
    return out


def recoloured():
    """The same shoes with red and green swapped, on purpose."""
    image = Image.open(product).convert("RGBA")
    r, g, b, a = image.split()
    path = work / "recoloured.png"
    Image.merge("RGBA", (g, r, b, a)).save(path)
    return path


# The real clip was made from the High Top Sneakers, so it is compared with that photo
HIGH_TOP = "High Top Sneakers", ROOT / "fixtures" / "photos" / "high-top-sneakers.jpg"
CANVAS = PRODUCT["title"], photo
cases = [("hand appears (real Wan clip)", *HIGH_TOP, ROOT / "fixtures" / "wan_real_clip_with_hand.mp4", "video", False),
         ("product recoloured on purpose", *CANVAS, clip("recoloured", recoloured()), "cheap", False),
         ("unchanged product", *CANVAS, clip("unchanged", product), "cheap", True)]
evidence, results = ROOT / "evidence" / "critic", []
for i, (name, title, real_photo, path, kind, should_pass) in enumerate(cases, 1):
    pictures = frames.critic_frames(path, evidence / f"case{i}")
    try:
        verdict = critic.criticise("live", caller(f"critic{i}"), title, kind, "hero", real_photo, pictures)
        passed, answer = verdict.passed, verdict.model_dump()
    except CallFailed as e:  # keep the other cases, and never count this one as right
        passed, answer = None, {"error": str(e)}
    results.append({"case": name, "should_pass": should_pass, "passed": passed, "answer": answer})
    print("OK   " if passed == should_pass else "WRONG" if passed is not None else "NO ANSWER", name, "->", answer)
(evidence / "result.json").write_text(json.dumps({"model": settings.vision_model, "results": results}, indent=2))
sys.exit(0 if all(r["passed"] == r["should_pass"] for r in results) else 1)
