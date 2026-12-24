"""Wan 2.2 image-to-video on a public Hugging Face Space, over plain HTTP.

https://huggingface.co/docs/hub/en/spaces-api-endpoints
"""
import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

import httpx

from app.core.config import settings
from app.core.exceptions import BadResponse, NotRun
from app.integrations.base import Job, Limits, check_response
from app.media import ffmpeg

NEGATIVE_PROMPT = (
    "hands, fingers, arms, people, person, face, text, letters, watermark, logo change, "
    "extra objects, duplicate product, changing shape, morphing, melting, changing colour, "
    "camera shake, blurry, low quality"
)
# Added to every prompt. When the camera turns or pulls back, the model invents what the photo does not
# show: seen live as a new label on a sandal, and as a shoe that disappeared
CAMERA_RULE = (
    "One continuous shot. The camera only moves slowly and straight towards the product. "
    "It never turns or pulls back. The product stays still and exactly as in the image."
)
STEPS = 6

# Words in the Space's answer that mean our job never got a GPU, so it cost nothing
FINAL_REFUSALS = ["quota", "credits", "illegal duration"]  # trying again does not help
TEMPORARY_REFUSALS = ["no gpu was available"]  # trying again may help


# ---------- Reading the Space's answer ----------

def read_clip_path(lines: Iterable[str]) -> str:
    """Read the Space's stream of events until the clip is finished, and return where it is.

    The fake video model uses this too, with recorded streams.
    """
    for line in lines:
        if not line.startswith("data:"):
            continue
        event = json.loads(line.removeprefix("data:"))

        if event["msg"] == "unexpected_error":
            if event.get("session_not_found"):
                raise BadResponse("the Space no longer has this job")
            raise BadResponse(f"the Space failed: {event['message']}")

        if event["msg"] == "process_completed":
            output = event["output"]
            if not event["success"]:
                _raise_failure(output)
            clip = output["data"][0]
            if clip.get("video"):  # some Gradio versions put the file one level deeper
                clip = clip["video"]
            return clip["path"]

    raise BadResponse("the result stream ended without a clip")


def _raise_failure(output: dict) -> None:
    """Decide whether the failure was free (NotRun) or may have used the GPU (BadResponse)."""
    parts = [output.get("title"), output.get("error")]
    reason = ": ".join(part for part in parts if part)[:200]
    if not reason:
        reason = "no reason given"

    lower_reason = reason.lower()
    if any(words in lower_reason for words in FINAL_REFUSALS):
        raise NotRun(reason, final=True)
    if any(words in lower_reason for words in TEMPORARY_REFUSALS):
        raise NotRun(reason)
    raise BadResponse(f"the Space failed: {reason}")


# ---------- The model ----------

class Wan:
    """Makes one clip in three steps: send the photo, wait for the result, download the clip.

    How the Space behaves (Gradio 6.1.0, seen on a local copy): it keeps a result until someone
    reads it, gives it only once, and drops the job if a listener disconnects first. So we start
    listening late, and only once.
    """

    provider = "huggingface"
    label = "Wan 2.2 on Hugging Face"
    model = "wan2.2-i2v-a14b"
    limits = Limits("GPU-seconds", per_day=settings.video_units_per_day)

    SPACE = "https://zerogpu-aoti-wan2-2-fp8da-aoti-faster.hf.space"
    API = SPACE + "/gradio_api"
    QUIET = 60  # seconds before we listen. If the app stops in this time, nothing is lost
    PATIENCE = 240  # then so many seconds for the result

    turn = threading.Lock()  # one clip at a time
    transport = None  # tests put a stand-in for the network here

    def generate(self, still: Path, prompt: str, seed: int, out: Path, job: Job) -> None:
        """Make the clip and save it at `out`. After a restart, `job` says how far we were."""
        if not settings.hf_token:
            raise NotRun("HF_TOKEN is not set in .env", final=True)

        headers = {"Authorization": f"Bearer {settings.hf_token}"}
        with httpx.Client(headers=headers, timeout=60, transport=self.transport) as http:
            seconds_waited = 0
            if job.id is None:
                self._submit(http, still, prompt, seed, job)
            else:  # the job was sent before a restart
                now = datetime.now(timezone.utc)
                seconds_waited = (now - job.started_at).total_seconds()

            if job.url is None:
                time.sleep(max(0, self.QUIET - seconds_waited))
                clip_path = self._wait_for_result(http, job.id)
                job.save_result_url(f"{self.API}/file={clip_path}")

            clip = self._download(http, job.url)

        self._save(clip, out)

    # Step 1

    def _submit(
        self, http: httpx.Client, still: Path, prompt: str, seed: int, job: Job
    ) -> None:
        try:
            image = self._upload(http, still)
            function_number = self._find_function(http)
        except NotRun:
            raise
        except Exception as error:  # nothing was sent to the GPU yet, so any problem here is free
            raise self._not_reached(error) from error

        # We choose the job id ourselves, so it is saved before the Space can start the job
        job.save_job_id(uuid.uuid4().hex)
        body = {
            "fn_index": function_number,
            "session_hash": job.id,
            # In the order of the Space's form: image, prompt, steps, negative prompt, seconds,
            # two guidance scales, seed, random seed
            "data": [
                image,
                f"{prompt} {CAMERA_RULE}",
                STEPS,
                NEGATIVE_PROMPT,
                settings.clip_seconds,
                1,
                1,
                seed,
                False,
            ],
        }
        try:
            response = http.post(f"{self.API}/queue/join", json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:  # it never arrived
            raise self._not_reached(error) from error
        check_response(response)

    def _upload(self, http: httpx.Client, still: Path) -> dict:
        files = {"files": ("still.jpg", still.read_bytes(), "image/jpeg")}
        response = http.post(f"{self.API}/upload", files=files)
        check_response(response)
        uploaded_path = response.json()[0]
        return {"path": uploaded_path, "meta": {"_type": "gradio.FileData"}}

    def _find_function(self, http: httpx.Client) -> int:
        """The Space numbers its functions. Look the number up, because it can change."""
        response = http.get(f"{self.SPACE}/config")
        response.raise_for_status()
        for function in response.json()["dependencies"]:
            if function["api_name"] == "generate_video":
                return function["id"]
        raise ValueError("the Space has no generate_video function")

    def _not_reached(self, error: Exception) -> NotRun:
        return NotRun(f"the Space could not be reached ({type(error).__name__})")

    # Step 2

    def _wait_for_result(self, http: httpx.Client, job_id: str) -> str:
        url = f"{self.API}/queue/data"
        params = {"session_hash": job_id}
        timeout = httpx.Timeout(30, read=60)
        with http.stream("GET", url, params=params, timeout=timeout) as response:
            response.raise_for_status()
            return read_clip_path(self._read_lines_in_time(response))

    def _read_lines_in_time(self, response: httpx.Response) -> Iterator[str]:
        """The stream itself never ends, so we stop after PATIENCE seconds.
        The Space sends a sign of life every 15 seconds, so this check always runs."""
        end = time.monotonic() + self.PATIENCE
        for line in response.iter_lines():
            if time.monotonic() > end:
                raise BadResponse(f"no result after {self.PATIENCE} seconds")
            yield line

    # Step 3

    def _download(self, http: httpx.Client, url: str) -> bytes:
        """The clip is already paid for, so try the download up to three times."""
        attempts = 3
        for attempt in range(1, attempts + 1):
            try:
                response = http.get(url)
                response.raise_for_status()
                return response.content
            except httpx.HTTPError:
                if attempt == attempts:
                    raise
                time.sleep(3)

    def _save(self, clip: bytes, out: Path) -> None:
        # Checked under another name first, so `out` is always a complete clip
        temporary_path = out.with_suffix(".tmp.mp4")
        temporary_path.write_bytes(clip)
        if ffmpeg.probe(temporary_path) < 2:
            raise BadResponse("the clip is too short")
        temporary_path.replace(out)
