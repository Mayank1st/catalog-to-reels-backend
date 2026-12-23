"""Reels, their shots and the critic's results."""
from typing import Sequence

from sqlalchemy import Row, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, aliased

from app.models import AiCall, CriticResult, Product, Reel, Shot


# ---------- Reels ----------

def reels(db: Session, brand_id: int, batch_id: int, *states: str) -> Sequence[Reel]:
    """By rank. All of them, or only those in one of `states`."""
    query = select(Reel).where(Reel.brand_id == brand_id, Reel.batch_id == batch_id).order_by(Reel.rank)
    return db.scalars(query.where(Reel.state.in_(states)) if states else query).all()


def without_shots(db: Session, brand_id: int, batch_id: int) -> Sequence[Reel]:
    has_shots = select(Shot.id).where(Shot.reel_id == Reel.id).exists()
    return db.scalars(select(Reel).where(Reel.brand_id == brand_id, Reel.batch_id == batch_id, Reel.state == "queued", ~has_shots)).all()


def products(db: Session, brand_id: int, batch_id: int) -> dict[int, Product]:
    rows = db.scalars(select(Product).join(Reel, Reel.product_id == Product.id).where(Reel.brand_id == brand_id, Reel.batch_id == batch_id))
    return {p.id: p for p in rows}


def queue_again(db: Session, brand_id: int, batch_id: int) -> None:
    """The reels of a failed batch that have no file yet."""
    db.execute(update(Reel).where(Reel.brand_id == brand_id, Reel.batch_id == batch_id, Reel.file_path.is_(None)).values(state="queued", error=None))


# ---------- Shots ----------

def shots(db: Session, brand_id: int, batch_id: int) -> Sequence[Shot]:
    """Every version, the oldest first."""
    return db.scalars(select(Shot).join(Reel, Reel.id == Shot.reel_id)
                      .where(Shot.brand_id == brand_id, Reel.batch_id == batch_id).order_by(Shot.version)).all()


def first_shots(db: Session, brand_id: int, batch_id: int) -> Sequence[Row[tuple[Shot, Reel, Product]]]:
    """What the director wrote, in the order of the reels."""
    return db.execute(select(Shot, Reel, Product).join(Reel, Reel.id == Shot.reel_id).join(Product, Product.id == Reel.product_id)
                      .where(Shot.brand_id == brand_id, Reel.batch_id == batch_id, Shot.version == 1).order_by(Reel.rank, Shot.position)).all()


def latest_shots(db: Session, brand_id: int, reel_id: int) -> Sequence[Shot]:
    """The newest version of each position."""
    other = aliased(Shot)
    newest = select(func.max(other.version)).where(other.reel_id == Shot.reel_id, other.position == Shot.position).scalar_subquery()
    return db.scalars(select(Shot).where(Shot.brand_id == brand_id, Shot.reel_id == reel_id, Shot.version == newest).order_by(Shot.position)).all()


def shot_version(db: Session, brand_id: int, reel_id: int, position: int, version: int) -> Shot | None:
    return db.scalar(select(Shot).where(Shot.brand_id == brand_id, Shot.reel_id == reel_id, Shot.position == position, Shot.version == version))


def give_up_unfinished(db: Session, brand_id: int, reel_id: int) -> None:
    db.execute(update(Shot).where(Shot.brand_id == brand_id, Shot.reel_id == reel_id, Shot.state != "done").values(state="needs_person"))


def waiting_for_video(db: Session, brand_id: int, batch_id: int) -> int:
    """Shots of this batch that were granted video and have not booked it yet."""
    booked = select(AiCall.id).where(AiCall.shot_id == Shot.id, AiCall.purpose == "video", AiCall.units > 0).exists()
    return db.scalar(select(func.count(Shot.id)).join(Reel, Reel.id == Shot.reel_id)
                     .where(Shot.brand_id == brand_id, Reel.batch_id == batch_id, Shot.version == 1, Shot.clip_no == 1, Shot.decision == "video",
                            Shot.clip_path.is_(None), ~booked))


def unfinished_redos(db: Session) -> Sequence[Shot]:
    """Of every brand: only for when the app starts."""
    newest = select(func.max(Shot.id)).where(Shot.reel_id == Reel.id).correlate(Reel).scalar_subquery()
    return db.scalars(select(Shot).join(Reel, Reel.id == Shot.reel_id).where(Reel.redoing, Shot.version > 1, Shot.id == newest)).all()


# ---------- Critic ----------

def critic_results(db: Session, brand_id: int, batch_id: int) -> Sequence[Row[tuple[CriticResult, Shot]]]:
    return db.execute(select(CriticResult, Shot).join(Shot, Shot.id == CriticResult.shot_id).join(Reel, Reel.id == Shot.reel_id)
                      .where(CriticResult.brand_id == brand_id, Reel.batch_id == batch_id).order_by(CriticResult.id)).all()


def add_critic_result(db: Session, brand_id: int, **values) -> None:
    """Once for each clip: after a restart, the first verdict stays."""
    db.execute(insert(CriticResult).values(brand_id=brand_id, **values).on_conflict_do_nothing())
