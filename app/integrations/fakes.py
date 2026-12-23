"""Stand-ins for the text service and the video model, for tests and for running without keys.

They follow fixed rules, look at nothing, and say so in every answer. They log under their own
provider names, so fake calls never use up the real quota.
"""
import json
import threading
import time

from app.core.config import settings
from app.core.money import money
from app.integrations.base import Limits
from app.integrations.video import clip_path
from app.media import ffmpeg

_lock = threading.Lock()


def _record(kind: str, purpose: str) -> None:
    """A list of calls kept apart from the database, so tests can compare the two."""
    with _lock, open(settings.data_dir / "fake_calls.jsonl", "a") as f:
        f.write(json.dumps({"kind": kind, "purpose": purpose}) + "\n")


class FakeText:
    provider, label, model = "fake-groq", "FAKE Groq", "fake-text"
    limits = Limits("tokens", settings.tokens_per_day)
    drift_once = True  # the first video clip after a start is failed on purpose, to show the redo

    def size(self, rules, facts, images, schema):
        return len((rules + json.dumps(facts, ensure_ascii=False)).encode()) // 3  # no pictures, so a day has room for several fake batches

    def ask(self, purpose, rules, facts, images, schema, room):
        _record("text", purpose)
        time.sleep(settings.fake_delay)
        return getattr(self, "_" + purpose.split("_")[0])(facts), None

    def _planner(self, facts):
        picks, kinds, photos = [], set(), set()
        for p in sorted(facts["products"], key=lambda p: (not p["clean_cutout"], -float(p["price"]))):
            kind = p["title"].lower().split(" in ")[0].split()[-1]
            if kind not in kinds and p["photo"] not in photos:
                picks.append(p)
                kinds.add(kind)
                photos.add(p["photo"])
        for p in sorted(facts["products"], key=lambda p: not p["clean_cutout"]):  # a small catalog may not have five kinds
            if p not in picks and p["photo"] not in photos:
                picks.append(p)
                photos.add(p["photo"])
        return {"picks": [{"product_id": p["product_id"], "rank": i + 1,
                           "reason": f"Fake planner: highest-priced item of its kind, {money(p["currency"], p["price"])}."}
                          for i, p in enumerate(picks[:5])]}

    def _director(self, facts):
        if "comment" in facts:
            old = facts["shot"]
            move = {"zoom_in": "zoom_out", "zoom_out": "pan", "pan": "parallax", "parallax": "zoom_in"}[old["cheap_motion"]]
            return {**old, "cheap_motion": move}
        name = " ".join(facts["title"].split()[:5])
        shot = lambda role, words, voice, move, seconds: dict(
            role=role, on_screen_text=words, voice_over=voice, cheap_motion=move, seconds=seconds,
            motion_prompt="Slow push-in, soft light moves across the product, the product stays still, empty studio.")
        return {"shots": [shot("hook", "Take a closer look", "Here is a closer look, so you can see every detail.", "zoom_in", 3.5),
                          shot("hero", "The whole look", "This is the whole look, simple and clean from top to bottom.", "parallax", 3.5),
                          shot("cta", name, f"{name}. {money(facts["currency"], facts["price"])}. Shop now.", "zoom_out", 4)]}

    def _budget(self, facts):
        out = []
        for s in facts["shots"]:
            hero = s["role"] == "hero" and s["product_rank"] <= 4
            out.append({"shot_id": s["shot_id"], "motion_value": 10 - s["product_rank"] if hero else 3,
                        "drift_risk": 1 + s["product_rank"] if hero else 2, "want": "video" if hero else "cheap",
                        "reason": "Fake budget agent: hero shots of the top 4 picks ask for video." if hero
                        else "Fake budget agent: only hero shots of the top 4 picks ask for video. This one uses cheap motion."})
        return {"decisions": out}

    def _critic(self, facts):
        if self.drift_once and facts["clip_kind"] == "video":
            self.drift_once = False
            return {"verdict": "changed", "shape_ok": False, "colour_ok": True, "logo_text_ok": True, "added_objects": [],
                    "issue": "Fake critic: this first failure is scripted, to show a redo. Nothing was compared."}
        return {"verdict": "same", "shape_ok": True, "colour_ok": True, "logo_text_ok": True, "added_objects": [],
                "issue": "Fake critic: always passes. Nothing was compared."}


DONE = ['data: {"msg": "process_completed", "success": true, "output": {"data": [{"path": "clip.mp4"}, 7]}}']


class FakeVideo:
    """Takes turns, books, saves its job and reads its answer the way the real one does."""
    provider, label, model = "fake-video", "FAKE video", "fake-video"
    limits = Limits("GPU-seconds", settings.video_units_per_day)
    turn = threading.Lock()

    def __init__(self):
        self.answers = []  # recorded event streams for the next clips; after these, every clip succeeds

    def generate(self, still, prompt, seed, out, job):
        if not job.id:
            time.sleep(settings.fake_delay)  # sending the photo
            job.submitted(f"fake-{job.row_id}")
            _record("video", "video")
        time.sleep(settings.fake_delay * 2)
        clip_path(self.answers.pop(0) if self.answers else DONE)
        tmp = out.with_suffix(".tmp.mp4")
        ffmpeg.run("-loop", 1, "-i", still, "-vf", "scale=1920:3328,zoompan=z='1+on*0.0014':x='iw/2-iw/zoom/2':"
                      "y='ih*0.6-ih*0.6/zoom':d=1:s=480x832:fps=16", "-frames:v", 57, "-pix_fmt", "yuv420p", tmp)
        tmp.replace(out)


text, video = FakeText(), FakeVideo()
