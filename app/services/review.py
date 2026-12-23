"""What a person does with finished reels: watch, approve, reject, or ask for one shot again."""
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.exceptions import Conflict, NotFound
from app.db.session import write
from app.models import Batch, CriticResult, Product, Reel, Shot
from app.repositories import base as base_repository
from app.repositories import reel as reel_repository
from app.schemas.reel import DecisionResponse
from app.schemas.shot import RedoResponse
from app.workers import runner

# A reel can be decided or redone only while it is finished, undecided and not being redone
REEL_IS_OPEN = (Reel.state.in_(["ready", "needs_person"]), ~Reel.redoing)


@dataclass
class ReelVideo:
    path: str
    download_name: str


def _get_row_or_404(db: Session, model, brand_id: int, row_id: int):
    row = base_repository.get_row(db, model, brand_id, row_id)
    if row is None:
        raise NotFound()
    return row


# ---------- Approve or reject ----------

def decide_reel(brand_id: int, reel_id: int, decision: str) -> DecisionResponse:
    with write() as db:
        reel = _get_row_or_404(db, Reel, brand_id, reel_id)
        if decision == "approved" and reel.file_path is None:
            raise Conflict("There is no reel file to approve")

        was_changed = base_repository.update_row(
            db, Reel, brand_id, reel_id, conditions=REEL_IS_OPEN, state=decision
        )
        if not was_changed:
            raise Conflict("This reel was already decided, or is still being made")
    return DecisionResponse(state=decision)


# ---------- Redo one shot ----------

def redo_shot(brand_id: int, shot_id: int, comment: str) -> RedoResponse:
    """Add a new version of the shot. The old one stays, in case the new one does not work."""
    with write() as db:
        shot = _get_row_or_404(db, Shot, brand_id, shot_id)
        newer_shot = reel_repository.get_shot_version(
            db, brand_id, shot.reel_id, shot.position, shot.version + 1
        )
        if newer_shot is not None:
            raise Conflict("This shot already has a newer version")

        was_changed = base_repository.update_row(
            db, Reel, brand_id, shot.reel_id, conditions=REEL_IS_OPEN, redoing=True
        )
        if not was_changed:
            raise Conflict("This reel is decided or already being redone")

        new_shot = _copy_shot_for_redo(shot, comment)
        db.add(new_shot)

    runner.start_redo(brand_id, new_shot.id)
    return RedoResponse(shot_id=str(new_shot.id), version=new_shot.version)


def _copy_shot_for_redo(shot: Shot, comment: str) -> Shot:
    if shot.want == "video":
        decision = "video"
        reason = "Redo after your comment. This shot asked for video, so it uses a redo clip."
    else:
        decision = "cheap"
        reason = "Redo after your comment. This shot did not ask for video, so it uses cheap motion."

    return Shot(
        brand_id=shot.brand_id,
        reel_id=shot.reel_id,
        position=shot.position,
        version=shot.version + 1,
        role=shot.role,
        seconds=shot.seconds,
        on_screen_text=shot.on_screen_text,
        voice_over=shot.voice_over,
        motion_prompt=shot.motion_prompt,
        cheap_motion=shot.cheap_motion,
        motion_value=shot.motion_value,
        drift_risk=shot.drift_risk,
        want=shot.want,
        decision=decision,
        decision_reason=reason,
        state="rendering",
        comment=comment,
    )


# ---------- Files ----------

def get_reel_video(db: Session, brand_id: int, reel_id: int) -> ReelVideo:
    reel = _get_row_or_404(db, Reel, brand_id, reel_id)
    if reel.file_path is None:
        raise NotFound()
    product = _get_row_or_404(db, Product, brand_id, reel.product_id)
    batch = _get_row_or_404(db, Batch, brand_id, reel.batch_id)
    return ReelVideo(
        path=reel.file_path, download_name=_make_download_name(product.title, batch.mode)
    )


def _make_download_name(title: str, mode: str) -> str:
    """"Blue Hat" becomes "blue-hat.mp4", or "blue-hat-FAKE.mp4" in fake mode."""
    name = ""
    for letter in title.lower():
        if letter.isascii() and letter.isalnum():
            name += letter
        else:
            name += "-"
    name = name.strip("-")
    if mode == "fake":
        name += "-FAKE"
    return name + ".mp4"


def get_critic_frame_path(
    db: Session, brand_id: int, result_id: int, frame_number: int
) -> str:
    critic_result = _get_row_or_404(db, CriticResult, brand_id, result_id)
    if frame_number < 1 or frame_number > len(critic_result.frames):
        raise NotFound()
    return critic_result.frames[frame_number - 1]
