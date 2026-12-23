"""Makes one shot in three steps: voice, clip, critic.

If the critic does not pass the clip, it is made once more. After that, a person decides.
"""
from pathlib import Path

from app import integrations
from app.agents import critic
from app.core.config import settings
from app.core.exceptions import CallFailed
from app.integrations.base import LocalModel
from app.media import cutout, ffmpeg, frames, stage, voice
from app.media.captions import VOICE_AT
from app.models import Batch, Product, Reel, Shot
from app.schemas.ai_call import CallRequest
from app.services import ledger, progress
from app.workers.ledger_caller import make_caller, make_retry_note

VOICE_MODEL = LocalModel("kokoro-v1.0")
WORD_TIMES_MODEL = LocalModel("whisper-base.en")

LONGEST_SHOT = 5  # seconds
SILENCE_AT_END = 0.3  # seconds after the voice


def make_shot(batch: Batch, product: Product, shot: Shot) -> None:
    """Every step saves its result on the shot, so we read the shot again before the next step."""
    shot = _reload(shot)
    if shot.voice_path is None:
        _make_voice(batch, shot)

    shot = _reload(shot)
    while shot.state not in ("done", "needs_person"):
        if shot.clip_path is None:
            progress.update_shot(shot, state="rendering")
            _make_clip(batch, product, shot)
        progress.update_shot(shot, state="checking")
        _check_clip(batch, product, _reload(shot))
        shot = _reload(shot)


def _reload(shot: Shot) -> Shot:
    return progress.get_row(Shot, shot.brand_id, shot.id)


def _get_folder(shot: Shot) -> Path:
    folder = settings.data_dir / "shots" / str(shot.id)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def make_stage(reel: Reel, product: Product, shot: Shot) -> stage.Stage:
    """The product on its coloured set."""
    picture = Path(product.cutout_path)
    # If the critic refused a cheap clip, only the cut-out can be wrong. So use the untouched photo
    is_second_cheap_clip = shot.decision == "cheap" and shot.clip_no > 1
    if is_second_cheap_clip:
        picture = cutout.card(Path(product.photo_path))
    return stage.Stage(picture, shot.role, reel.rank)


# ---------- Step 1: voice ----------

def _make_voice(batch: Batch, shot: Shot) -> None:
    voice_path = _get_folder(shot) / "voice.wav"
    call = make_caller(batch, f"shot:{shot.id}", shot.id)

    def speak(job: ledger.Job):
        return {"seconds": voice.speak(shot.voice_over, voice_path)}, None

    def time_words(job: ledger.Job):
        return {"words": voice.time_words(shot.voice_over, voice_path)}, None

    voice_seconds = call("voice", VOICE_MODEL, 1, speak)["seconds"]
    words = call("word_times", WORD_TIMES_MODEL, 1, time_words)["words"]

    progress.update_shot(
        shot,
        voice_path=str(voice_path),
        words=words,
        seconds=_get_shot_length(shot, voice_seconds),
    )


def _get_shot_length(shot: Shot, voice_seconds: float) -> float:
    """What the director asked for, or longer if the voice needs it."""
    seconds = max(shot.seconds, VOICE_AT + voice_seconds + SILENCE_AT_END)
    seconds = min(seconds, LONGEST_SHOT)
    return round(seconds * stage.FPS) / stage.FPS  # a whole number of frames


# ---------- Step 2: clip ----------

def _make_clip(batch: Batch, product: Product, shot: Shot) -> None:
    reel = progress.get_row(Reel, shot.brand_id, shot.reel_id)

    if shot.decision == "video":
        try:
            clip_path = _make_video_clip(batch, product, reel, shot)
        except CallFailed as error:
            _switch_to_cheap_motion(shot, error)
            shot = _reload(shot)
            clip_path = _make_cheap_clip(product, reel, shot)
    else:
        clip_path = _make_cheap_clip(product, reel, shot)

    progress.update_shot(shot, clip_path=str(clip_path), attempt=1, retry_at=None)


def _get_clip_path(shot: Shot) -> Path:
    return _get_folder(shot) / f"clip{shot.clip_no}-{shot.decision}.mp4"


def _switch_to_cheap_motion(shot: Shot, error: CallFailed) -> None:
    note = f"No video clip ({error}). Using cheap motion."
    progress.update_shot(
        shot,
        decision="cheap",
        decision_reason=f"{shot.decision_reason} {note}",
        note=note,
        attempt=1,
        retry_at=None,
    )


def _make_cheap_clip(product: Product, reel: Reel, shot: Shot) -> Path:
    """Zoom, pan or parallax on the still picture. Free, and it never changes the product."""
    clip_path = _get_clip_path(shot)
    if not clip_path.exists():  # it may be there from before a restart
        scene = make_stage(reel, product, shot)
        frames.cheap_clip(scene, shot.cheap_motion, shot.seconds, clip_path)
    return clip_path


def _make_video_clip(batch: Batch, product: Product, reel: Reel, shot: Shot) -> Path:
    """Real image-to-video, paid from the small daily allowance."""
    clip_path = _get_clip_path(shot)
    still_path = _get_folder(shot) / "still.jpg"
    frames.video_still(make_stage(reel, product, shot), still_path)
    video_model = integrations.video_model(batch.mode)
    seed = shot.id * 1000 + shot.clip_no  # a new clip of the same shot gets another seed

    def generate(job: ledger.Job):
        video_model.generate(still_path, shot.motion_prompt, seed, clip_path, job)
        return {"file": clip_path.name, "seconds": ffmpeg.probe(clip_path)}, None

    request = _make_video_request(batch, shot, video_model)
    on_retry = make_retry_note(shot, "Video provider")
    # One clip at a time. The units are booked only when it is this shot's turn, so a crash can
    # only touch the one clip that is being made
    with video_model.turn:
        ledger.call_with_budget(request, generate, on_retry)
    return clip_path


def _make_video_request(batch: Batch, shot: Shot, video_model) -> CallRequest:
    is_redo = shot.clip_no > 1 or shot.version > 1
    if is_redo:
        purpose = "video_redo"
        clips_per_batch = settings.video_redos_per_batch
    else:
        purpose = "video"
        clips_per_batch = settings.video_shots_per_batch

    return CallRequest(
        brand_id=batch.brand_id,
        batch_id=batch.id,
        run=batch.run,
        target=f"shot:{shot.id}:clip{shot.clip_no}",
        shot_id=shot.id,
        purpose=purpose,
        provider=video_model.provider,
        model=video_model.model,
        units=settings.clip_units,
        limits=video_model.limits,
        batch_cap=clips_per_batch * settings.clip_units,
        keep_promised_clips=is_redo,  # a redo must not take the clip of a shot that still waits
        scarce=True,
    )


# ---------- Step 3: critic ----------

def _check_clip(batch: Batch, product: Product, shot: Shot) -> None:
    """Compare five frames of the clip with the real photo. A clip that was not checked never passes."""
    frames_folder = _get_folder(shot) / f"frames{shot.clip_no}"
    clip_frames = frames.critic_frames(Path(shot.clip_path), frames_folder)
    call = make_caller(
        batch,
        f"shot:{shot.id}:clip{shot.clip_no}",
        shot.id,
        on_retry=make_retry_note(shot, "Critic"),
    )

    verdict = None
    problem = None
    try:
        verdict = critic.check_clip(
            batch.mode,
            call,
            product_title=product.title,
            clip_kind=shot.decision,
            role=shot.role,
            photo=Path(product.photo_path),
            frames=clip_frames,
        )
    except CallFailed as error:
        problem = f"The critic did not answer ({error}). This clip has not been checked."
    progress.save_verdict(shot, verdict, problem, clip_frames)
