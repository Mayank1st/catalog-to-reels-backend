"""What a person does with finished reels: watch, approve, reject, or ask for one shot again."""
from sqlalchemy.orm import Session

from app.core.exceptions import Conflict, NotFound
from app.db.session import write
from app.models import Batch, CriticResult, Product, Reel, Shot
from app.repositories import base
from app.repositories import reel as reels
from app.schemas.reel import Decided
from app.schemas.shot import RedoStarted
from app.workers import runner

OPEN = (Reel.state.in_(["ready", "needs_person"]), ~Reel.redoing)  # can still be decided or redone
COPIED = ("brand_id", "reel_id", "position", "role", "seconds", "on_screen_text", "voice_over", "motion_prompt", "cheap_motion", "motion_value",
          "drift_risk", "want")


def _mine(db: Session, model, brand_id: int, row_id: int):
    """A row of this brand, or 404."""
    row = base.get(db, model, brand_id, row_id)
    if not row:
        raise NotFound
    return row


def decide(brand_id: int, reel_id: int, decision: str) -> Decided:
    with write() as db:
        reel = _mine(db, Reel, brand_id, reel_id)
        if decision == "approved" and not reel.file_path:
            raise Conflict("There is no reel file to approve")
        if not base.change(db, Reel, brand_id, reel_id, *OPEN, state=decision):
            raise Conflict("This reel was already decided, or is still being made")
    return Decided(state=decision)


def redo(brand_id: int, shot_id: int, comment: str) -> RedoStarted:
    """Add a new version of the shot. The old one stays, in case the new one does not work."""
    with write() as db:
        shot = _mine(db, Shot, brand_id, shot_id)
        if reels.shot_version(db, brand_id, shot.reel_id, shot.position, shot.version + 1):
            raise Conflict("This shot already has a newer version")
        if not base.change(db, Reel, brand_id, shot.reel_id, *OPEN, redoing=True):
            raise Conflict("This reel is decided or already being redone")
        video = shot.want == "video"
        reason = ("Redo after your comment. This shot asked for video, so it uses a redo clip." if video
                  else "Redo after your comment. This shot did not ask for video, so it uses cheap motion.")
        new = Shot(**{c: getattr(shot, c) for c in COPIED}, version=shot.version + 1, decision="video" if video else "cheap", decision_reason=reason,
                   state="rendering", comment=comment)
        db.add(new)
    runner.start_redo(brand_id, new.id)
    return RedoStarted(shot_id=str(new.id), version=new.version)


# ---------- Files ----------

def video(db: Session, brand_id: int, reel_id: int) -> tuple[str, str]:
    """The reel's file, and the name it gets when it is downloaded."""
    reel = _mine(db, Reel, brand_id, reel_id)
    if not reel.file_path:
        raise NotFound
    title = _mine(db, Product, brand_id, reel.product_id).title.lower()
    fake = "-FAKE" if _mine(db, Batch, brand_id, reel.batch_id).mode == "fake" else ""
    return reel.file_path, "".join(c if c.isalnum() and c.isascii() else "-" for c in title).strip("-") + fake + ".mp4"


def critic_frame(db: Session, brand_id: int, result_id: int, n: int) -> str:
    frames = _mine(db, CriticResult, brand_id, result_id).frames
    if not 1 <= n <= len(frames):
        raise NotFound
    return frames[n - 1]
