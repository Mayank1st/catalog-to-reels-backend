"""Wan 2.2 on a public Hugging Face Space, over plain HTTP: https://huggingface.co/docs/hub/en/spaces-api-endpoints"""
import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx

from app.core.config import settings
from app.core.exceptions import BadResponse, NotRun
from app.integrations.base import Job, Limits, check
from app.media import ffmpeg

NEGATIVE = ("hands, fingers, arms, people, person, face, text, letters, watermark, logo change, extra objects, duplicate product, "
            "changing shape, morphing, melting, changing colour, camera shake, blurry, low quality")


REFUSED = {"quota": True, "credits": True, "illegal duration": True, "no gpu was available": False}  # ZeroGPU's words -> is it pointless to retry?


def clip_path(lines) -> str:
    """Read the Space's event stream up to the finished clip. The fake uses this too, with recorded streams."""
    for line in lines:
        if not line.startswith("data:"):
            continue
        event = json.loads(line[5:])
        if event["msg"] == "unexpected_error":
            raise BadResponse("the Space no longer has this job" if event.get("session_not_found") else f"the Space failed: {event['message']}")
        if event["msg"] == "process_completed":
            out = event["output"]
            if event["success"]:
                return (out["data"][0].get("video") or out["data"][0])["path"]
            why = ": ".join(filter(None, (out.get("title"), out.get("error"))))[:200] or "no reason given"
            for words, final in REFUSED.items():
                if words in why.lower():
                    raise NotRun(why, final=final)  # it never got a GPU
            raise BadResponse(f"the Space failed: {why}")
    raise BadResponse("the result stream ended without a clip")


class Wan:
    """Wan 2.2 image-to-video on a public Hugging Face Space.

    What its Gradio (6.1.0) does, seen on a local copy: it keeps a result until someone reads it, hands it over once,
    and drops the job if a listener disconnects first. So we listen late, and once.
    """
    provider, label, model = "huggingface", "Wan 2.2 on Hugging Face", "wan2.2-i2v-a14b"
    limits = Limits("GPU-seconds", settings.video_units_per_day)
    SPACE = "https://zerogpu-aoti-wan2-2-fp8da-aoti-faster.hf.space"
    API = SPACE + "/gradio_api"
    QUIET = 60  # seconds before we listen. A crash in this time loses nothing
    PATIENCE = 240  # then this long for the result; the stream itself stays open for ever
    turn = threading.Lock()  # one clip at a time; taken before the units are booked
    transport = None  # tests put a stand-in for the network here

    def generate(self, still: Path, prompt: str, seed: int, out: Path, job: Job) -> None:
        if not settings.hf_token:
            raise NotRun("HF_TOKEN is not set in .env", final=True)
        with httpx.Client(headers={"Authorization": f"Bearer {settings.hf_token}"}, timeout=60, transport=self.transport) as http:
            waited = 0
            if not job.id:
                self._submit(http, still, prompt, seed, job)
            else:  # the app was restarted
                waited = (datetime.now(timezone.utc) - job.started_at).total_seconds()
            if not job.url:
                time.sleep(max(0, self.QUIET - waited))
                job.finished_at_url(f"{self.API}/file={self._listen(http, job.id)}")
            for last in (False, False, True):  # the clip is already paid for, so try the download again
                try:
                    r = http.get(job.url)
                    r.raise_for_status()
                    break
                except httpx.HTTPError:
                    if last:
                        raise
                    time.sleep(3)
        tmp = out.with_suffix(".tmp.mp4")
        tmp.write_bytes(r.content)
        if ffmpeg.probe(tmp) < 2:
            raise BadResponse("the clip is too short")
        tmp.replace(out)

    def _submit(self, http: httpx.Client, still: Path, prompt: str, seed: int, job: Job) -> None:
        try:  # nothing here can cost a clip, whatever goes wrong
            r = http.post(f"{self.API}/upload", files={"files": ("still.jpg", still.read_bytes(), "image/jpeg")})
            check(r)
            image = {"path": r.json()[0], "meta": {"_type": "gradio.FileData"}}
            functions = http.get(f"{self.SPACE}/config").raise_for_status().json()["dependencies"]
            number = next(f["id"] for f in functions if f["api_name"] == "generate_video")
        except NotRun:
            raise
        except Exception as e:
            raise NotRun(f"the Space could not be reached ({type(e).__name__})") from e
        job.submitted(uuid.uuid4().hex)  # we choose the id, so it is saved before the Space can start
        try:
            r = http.post(f"{self.API}/queue/join", json={"fn_index": number, "session_hash": job.id,
                          "data": [image, prompt, 6, NEGATIVE, settings.clip_seconds, 1, 1, seed, False]})
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise NotRun(f"the Space could not be reached ({type(e).__name__})") from e
        check(r)

    def _listen(self, http: httpx.Client, job_id: str) -> str:
        end = time.monotonic() + self.PATIENCE

        def lines(r):
            for line in r.iter_lines():  # there is a heartbeat every 15 s, so this check always runs
                if time.monotonic() > end:
                    raise BadResponse(f"no result after {self.PATIENCE} seconds")
                yield line

        with http.stream("GET", f"{self.API}/queue/data", params={"session_hash": job_id}, timeout=httpx.Timeout(30, read=60)) as r:
            r.raise_for_status()
            return clip_path(lines(r))
