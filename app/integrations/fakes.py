"""Stand-ins for the text service and the video model, for tests and for running without keys.

They follow fixed rules, look at nothing, and say so in every answer. They have their own provider
names, so fake calls never use up the real quota.
"""
import json
import threading
import time

from app.core.config import settings
from app.core.money import money
from app.integrations.base import Limits
from app.integrations.video import read_clip_path
from app.media import ffmpeg

_file_lock = threading.Lock()


def _record_call(kind: str, purpose: str) -> None:
    """A list of calls kept apart from the database, so tests can compare the two."""
    line = json.dumps({"kind": kind, "purpose": purpose})
    with _file_lock:
        with open(settings.data_dir / "fake_calls.jsonl", "a") as file:
            file.write(line + "\n")


# ---------- The text service ----------

class FakeText:
    provider = "fake-groq"
    label = "FAKE Groq"
    model = "fake-text"
    limits = Limits("tokens", per_day=settings.tokens_per_day)
    drift_once = True  # the first video clip after a start is failed on purpose, to show the redo

    def size(self, rules, facts, images, schema):
        # Pictures are not counted, so a day has room for several fake batches
        text = rules + json.dumps(facts, ensure_ascii=False)
        return len(text.encode()) // 3

    def ask(self, purpose, rules, facts, images, schema, max_answer_tokens):
        _record_call("text", purpose)
        time.sleep(settings.fake_delay)
        answer = self._answer(purpose, facts)
        return answer, None

    def _answer(self, purpose, facts):
        if purpose == "planner":
            return self._planner(facts)
        if purpose == "director":
            return self._director(facts)
        if purpose == "director_redo":
            return self._director_redo(facts)
        if purpose == "budget":
            return self._budget(facts)
        if purpose == "critic":
            return self._critic(facts)
        raise ValueError(f"no fake answer for {purpose}")

    def _planner(self, facts):
        """The highest-priced product of each kind, those with a clean cut-out first."""
        products = facts["products"]

        def by_cutout_then_price(product):
            return (not product["clean_cutout"], -float(product["price"]))

        def by_cutout(product):
            return not product["clean_cutout"]

        picked = []
        used_kinds = set()
        used_photos = set()
        for product in sorted(products, key=by_cutout_then_price):
            kind = _get_kind(product["title"])
            if kind not in used_kinds and product["photo"] not in used_photos:
                picked.append(product)
                used_kinds.add(kind)
                used_photos.add(product["photo"])

        # A small catalog may not have five kinds, so fill up with any other product
        for product in sorted(products, key=by_cutout):
            if product not in picked and product["photo"] not in used_photos:
                picked.append(product)
                used_photos.add(product["photo"])

        picks = []
        for rank, product in enumerate(picked[:5], start=1):
            price = money(product["currency"], product["price"])
            pick = {
                "product_id": product["product_id"],
                "rank": rank,
                "reason": f"Fake planner: highest-priced item of its kind, {price}.",
            }
            picks.append(pick)
        return {"picks": picks}

    def _director(self, facts):
        name = " ".join(facts["title"].split()[:5])
        price = money(facts["currency"], facts["price"])
        motion_prompt = (
            "Slow push-in, soft light moves across the product, the product stays still, empty studio."
        )
        hook = {
            "role": "hook",
            "on_screen_text": "Take a closer look",
            "voice_over": "Here is a closer look, so you can see every detail.",
            "cheap_motion": "zoom_in",
            "seconds": 3.5,
            "motion_prompt": motion_prompt,
        }
        hero = {
            "role": "hero",
            "on_screen_text": "The whole look",
            "voice_over": "This is the whole look, simple and clean from top to bottom.",
            "cheap_motion": "parallax",
            "seconds": 3.5,
            "motion_prompt": motion_prompt,
        }
        cta = {
            "role": "cta",
            "on_screen_text": name,
            "voice_over": f"{name}. {price}. Shop now.",
            "cheap_motion": "zoom_out",
            "seconds": 4,
            "motion_prompt": motion_prompt,
        }
        return {"shots": [hook, hero, cta]}

    def _director_redo(self, facts):
        """The same shot with another camera move, so that a change can be seen."""
        next_move = {
            "zoom_in": "zoom_out",
            "zoom_out": "pan",
            "pan": "parallax",
            "parallax": "zoom_in",
        }
        old_shot = facts["shot"]
        return {**old_shot, "cheap_motion": next_move[old_shot["cheap_motion"]]}

    def _budget(self, facts):
        decisions = []
        for shot in facts["shots"]:
            rank = shot["product_rank"]
            if shot["role"] == "hero" and rank <= 4:
                decision = {
                    "shot_id": shot["shot_id"],
                    "motion_value": 10 - rank,
                    "drift_risk": 1 + rank,
                    "want": "video",
                    "reason": "Fake budget agent: hero shots of the top 4 picks ask for video.",
                }
            else:
                decision = {
                    "shot_id": shot["shot_id"],
                    "motion_value": 3,
                    "drift_risk": 2,
                    "want": "cheap",
                    "reason": (
                        "Fake budget agent: only hero shots of the top 4 picks ask for video. "
                        "This one uses cheap motion."
                    ),
                }
            decisions.append(decision)
        return {"decisions": decisions}

    def _critic(self, facts):
        if self.drift_once and facts["clip_kind"] == "video":
            self.drift_once = False
            return {
                "items_in_photo": 1,
                "items_in_frames": [1, 1, 1, 1, 1],
                "verdict": "changed",
                "shape_ok": False,
                "colour_ok": True,
                "logo_text_ok": True,
                "added_objects": [],
                "issue": (
                    "Fake critic: this first failure is scripted, to show a redo. "
                    "Nothing was compared."
                ),
            }
        return {
            "items_in_photo": 1,
            "items_in_frames": [1, 1, 1, 1, 1],
            "verdict": "same",
            "shape_ok": True,
            "colour_ok": True,
            "logo_text_ok": True,
            "added_objects": [],
            "issue": "Fake critic: always passes. Nothing was compared.",
        }


def _get_kind(title: str) -> str:
    """The last word before " in ": "Soft Hoodie in Jam" is a "hoodie"."""
    name = title.lower().split(" in ")[0]
    return name.split()[-1]


# ---------- The video model ----------

# What the real Space sends when a clip is ready
SUCCESS_STREAM = [
    'data: {"msg": "process_completed", "success": true, "output": {"data": [{"path": "clip.mp4"}, 7]}}'
]


class FakeVideo:
    """Takes turns, books units, saves its job and reads its answer the way the real one does.
    The clip is only a slow zoom, made by ffmpeg."""

    provider = "fake-video"
    label = "FAKE video"
    model = "fake-video"
    limits = Limits("GPU-seconds", per_day=settings.video_units_per_day)
    turn = threading.Lock()

    def __init__(self):
        # Tests put recorded event streams here. When the list is empty, every clip succeeds
        self.answers = []

    def generate(self, still, prompt, seed, out, job):
        if job.id is None:
            time.sleep(settings.fake_delay)  # sending the photo
            job.save_job_id(f"fake-{job.row_id}")
            _record_call("video", "video")
        time.sleep(settings.fake_delay * 2)  # making the clip

        stream = SUCCESS_STREAM
        if self.answers:
            stream = self.answers.pop(0)
        read_clip_path(stream)  # raises the same errors as the real one

        temporary_path = out.with_suffix(".tmp.mp4")
        zoom = (
            "scale=1920:3328,"
            "zoompan=z='1+on*0.0014':x='iw/2-iw/zoom/2':y='ih*0.6-ih*0.6/zoom':d=1:s=480x832:fps=16"
        )
        ffmpeg.run(
            "-loop", 1,
            "-i", still,
            "-vf", zoom,
            "-frames:v", 57,
            "-pix_fmt", "yuv420p",
            temporary_path,
        )
        temporary_path.replace(out)


text = FakeText()
video = FakeVideo()
