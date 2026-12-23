"""Starting, retrying and showing a batch. workers/batch.py does the work."""
from itertools import accumulate

from sqlalchemy.orm import Session

from app.core import clock, security
from app.core.config import settings
from app.core.exceptions import Conflict, Invalid, NotFound
from app.db.session import write
from app.models import Batch, CriticResult, Shot
from app.repositories import base
from app.repositories import batch as batches
from app.repositories import catalog, reel
from app.schemas.batch import BatchOut, BatchRetried, BatchStarted, RunToken
from app.schemas.reel import ReelOut
from app.schemas.shot import CriticResultOut, ShotOut, ShotPlanOut
from app.services.catalog import product_out
from app.workers import runner


def run_token(brand_id: int) -> RunToken:
    return RunToken(run_token=security.new_run_token(brand_id))


def start(brand_id: int, token: str) -> BatchStarted:
    if not security.run_token_ok(token, brand_id):
        raise Invalid("Open the start form again")
    with write() as db:
        if old := batches.by_key(db, brand_id, token):
            return BatchStarted(batch_id=str(old.id), created=False)
        if batches.is_running(db, brand_id):
            raise Conflict("A batch is already running")
        if catalog.is_importing(db, brand_id):
            raise Conflict("Wait for the import to finish")
        if catalog.photos_for_sale(db, brand_id) < 5:
            raise Invalid("A batch needs at least 5 available products with different photos")
        batch = Batch(brand_id=brand_id, idem_key=token, mode=settings.ai_mode, state="planning", started_at=clock.now())
        db.add(batch)
    runner.start_batch(brand_id, batch.id)
    return BatchStarted(batch_id=str(batch.id), created=True)


def retry(brand_id: int, batch_id: int) -> BatchRetried:
    with write() as db:
        batch = base.get(db, Batch, brand_id, batch_id)
        if not batch:
            raise NotFound
        if batch.state != "failed":
            raise Conflict("Only a failed batch can be retried")
        if batches.is_running(db, brand_id):
            raise Conflict("A batch is already running")
        base.change(db, Batch, brand_id, batch_id, state="planning", run=Batch.run + 1, error=None, finished_at=None)
        reel.queue_again(db, brand_id, batch_id)
    runner.start_batch(brand_id, batch_id)
    return BatchRetried()


# ---------- Showing ----------

def view(db: Session, brand_id: int, batch_id: str) -> BatchOut:
    if batch_id == "latest":
        batch = batches.latest(db, brand_id)
        if not batch:
            raise NotFound("No batch yet")
    elif not (batch_id.isdecimal() and (batch := base.get(db, Batch, brand_id, int(batch_id)))):
        raise NotFound
    products = reel.products(db, brand_id, batch.id)
    shots = reel.shots(db, brand_id, batch.id)
    checks = reel.critic_results(db, brand_id, batch.id)

    def reel_out(r) -> ReelOut:
        latest = [s for _, s in sorted({s.position: s for s in shots if s.reel_id == r.id}.items())]
        starts = accumulate((s.seconds for s in latest), initial=0)
        url = f"/api/reels/{r.id}/video?v={r.file_version}" if r.file_path else None
        return ReelOut(id=str(r.id), rank=r.rank, reason=r.reason, state=r.state, error=r.error, product=product_out(products[r.product_id]),
                       redoing=r.redoing, video_url=url, download_url=url and url + "&download=1",
                       shots=[_shot_out(s, at, [_critic_out(c, of) for c, of in checks if (of.reel_id, of.position) == (r.id, s.position)])
                              for s, at in zip(latest, starts)])

    return BatchOut(id=str(batch.id), mode=batch.mode, state=batch.state, error=batch.error, started_at=batch.started_at,
                    finished_at=batch.finished_at, reels=[reel_out(r) for r in reel.reels(db, brand_id, batch.id)])


def _shot_out(s: Shot, start_seconds: float, results: list[CriticResultOut]) -> ShotOut:
    return ShotOut(id=str(s.id), **ShotPlanOut.model_validate(s).model_dump(), max_attempts=settings.max_attempts,
                   start_seconds=round(start_seconds, 3), critic_results=results)


def _critic_out(c: CriticResult, shot: Shot) -> CriticResultOut:
    return CriticResultOut(id=str(c.id), version=shot.version, attempt=c.attempt, clip_kind=c.clip_kind, verdict=c.verdict, shape_ok=c.shape_ok,
                           colour_ok=c.colour_ok, logo_text_ok=c.logo_text_ok, added_objects=c.added_objects, issue=c.issue,
                           checked_at=c.checked_at, frame_urls=[f"/api/critic-results/{c.id}/frames/{n}" for n in range(1, 6)])
