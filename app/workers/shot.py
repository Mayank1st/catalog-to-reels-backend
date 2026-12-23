"""Makes one shot: voice, clip, critic. A clip that changed the product is made once more; after that a person decides."""
from functools import partial
from pathlib import Path

from app import integrations
from app.agents import critic
from app.core.config import settings
from app.core.exceptions import CallFailed
from app.integrations.base import Limits
from app.media import cutout, ffmpeg, frames, stage, voice
from app.media.captions import VOICE_AT
from app.models import Batch, Product, Reel, Shot
from app.services import ledger, progress

LOCAL = Limits("runs")


def caller(batch: Batch, target: str, shot_id: int | None = None, **options):
    """The ledger's `call`, told whom it is for."""
    return partial(ledger.call, ledger.Scope(batch.brand_id, batch.id, target, batch.run, shot_id), **options)


def product_facts(p: Product) -> dict:
    return {"title": p.title, "description": p.description[:600], "price": p.price, "currency": p.currency, "tags": p.tags[:200]}


def retry_note(shot: Shot, who: str):
    def on_retry(attempt: int, at: str | None, error: str | None) -> None:
        progress.set_shot(shot, attempt=attempt, retry_at=at, note=f"{who}: {error}" if error else None)
    return on_retry


def stage_of(reel: Reel, product: Product, shot: Shot) -> stage.Stage:
    """The product on its set. A cheap clip made again uses the photo card: only the cut-out can have been wrong."""
    again = shot.decision == "cheap" and shot.clip_no > 1
    return stage.Stage(cutout.card(Path(product.photo_path)) if again else Path(product.cutout_path), shot.role, reel.rank)


def make_shot(batch: Batch, product: Product, shot: Shot) -> None:
    now = lambda: progress.get(Shot, shot.brand_id, shot.id)
    _voice(batch, now())
    while (shot := now()).state not in ("done", "needs_person"):
        if not shot.clip_path:
            progress.set_shot(shot, state="rendering")
            _make_clip(batch, product, shot)
        progress.set_shot(shot, state="checking")
        _check_clip(batch, product, now())


def _folder(shot: Shot) -> Path:
    folder = settings.data_dir / "shots" / str(shot.id)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _voice(batch: Batch, shot: Shot) -> None:
    if shot.voice_path:
        return
    path = _folder(shot) / "voice.wav"
    call = caller(batch, f"shot:{shot.id}", shot.id)
    length = call("voice", "local", "kokoro-v1.0", 1, LOCAL, lambda job: ({"seconds": voice.speak(shot.voice_over, path)}, None))["seconds"]
    words = call("word_times", "local", "whisper-base.en", 1, LOCAL, lambda job: ({"words": voice.time_words(shot.voice_over, path)}, None))["words"]
    seconds = round(min(5, max(shot.seconds, length + VOICE_AT + 0.3)) * stage.FPS) / stage.FPS  # whole frames
    progress.set_shot(shot, voice_path=str(path), words=words, seconds=seconds)


def _make_clip(batch: Batch, product: Product, shot: Shot) -> None:
    out = _folder(shot) / f"clip{shot.clip_no}-{shot.decision}.mp4"
    scene = lambda: stage_of(progress.get(Reel, shot.brand_id, shot.reel_id), product, shot)
    if shot.decision == "video":
        try:
            _video_clip(batch, shot, scene(), out)
        except CallFailed as e:
            note = f"No video clip ({e}). Using cheap motion."
            progress.set_shot(shot, decision="cheap", note=note, attempt=1, retry_at=None, decision_reason=f"{shot.decision_reason} {note}")
            return _make_clip(batch, product, progress.get(Shot, shot.brand_id, shot.id))
    elif not out.exists():
        frames.cheap_clip(scene(), shot.cheap_motion, shot.seconds, out)
    progress.set_shot(shot, clip_path=str(out), attempt=1, retry_at=None)


def _video_clip(batch: Batch, shot: Shot, scene: stage.Stage, out: Path) -> None:
    video = integrations.video_model(batch.mode)
    redo = shot.clip_no > 1 or shot.version > 1
    clips = settings.video_redos_per_batch if redo else settings.video_shots_per_batch
    still = _folder(shot) / "still.jpg"
    frames.video_still(scene, still)
    seed = shot.id * 1000 + shot.clip_no

    def make(job):
        video.generate(still, shot.motion_prompt, seed, out, job)
        return {"file": out.name, "seconds": ffmpeg.probe(out)}, None

    options = {"leave": ledger.promised(batch.brand_id, batch.id)} if redo else {}
    call = caller(batch, f"shot:{shot.id}:clip{shot.clip_no}", shot.id, on_retry=retry_note(shot, "Video provider"), **options)
    with video.turn:  # wait first, book second: a crash can only touch the one clip being sent
        call("video_redo" if redo else "video", video.provider, video.model, settings.clip_units, video.limits, make,
             batch_cap=clips * settings.clip_units, scarce=True)


def _check_clip(batch: Batch, product: Product, shot: Shot) -> None:
    pictures = frames.critic_frames(Path(shot.clip_path), _folder(shot) / f"frames{shot.clip_no}")
    call = caller(batch, f"shot:{shot.id}:clip{shot.clip_no}", shot.id, on_retry=retry_note(shot, "Critic"))
    verdict = problem = None
    try:
        verdict = critic.criticise(batch.mode, call, product.title, shot.decision, shot.role, Path(product.photo_path), pictures)
    except CallFailed as e:  # an unchecked clip never passes
        problem = f"The critic did not answer ({e}). This clip has not been checked."
    progress.judged(shot, verdict, problem, pictures)
