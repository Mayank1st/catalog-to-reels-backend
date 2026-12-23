"""Reels, their shots and the critic's results."""
from typing import Sequence

from sqlalchemy import Row, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, aliased

from app.models import AiCall, CriticResult, Product, Reel, Shot


# ---------- Reels ----------

def get_reels(db: Session, brand_id: int, batch_id: int) -> Sequence[Reel]:
    query = (
        select(Reel)
        .where(Reel.brand_id == brand_id, Reel.batch_id == batch_id)
        .order_by(Reel.rank)
    )
    return db.scalars(query).all()


def get_reels_in_states(
    db: Session, brand_id: int, batch_id: int, states: list[str]
) -> Sequence[Reel]:
    query = (
        select(Reel)
        .where(Reel.brand_id == brand_id, Reel.batch_id == batch_id, Reel.state.in_(states))
        .order_by(Reel.rank)
    )
    return db.scalars(query).all()


def get_reels_without_shots(db: Session, brand_id: int, batch_id: int) -> Sequence[Reel]:
    has_shots = select(Shot.id).where(Shot.reel_id == Reel.id).exists()
    query = select(Reel).where(
        Reel.brand_id == brand_id,
        Reel.batch_id == batch_id,
        Reel.state == "queued",
        ~has_shots,
    )
    return db.scalars(query).all()


def get_products_of_batch(db: Session, brand_id: int, batch_id: int) -> Sequence[Product]:
    query = (
        select(Product)
        .join(Reel, Reel.product_id == Product.id)
        .where(Reel.brand_id == brand_id, Reel.batch_id == batch_id)
    )
    return db.scalars(query).all()


def queue_unfinished_reels(db: Session, brand_id: int, batch_id: int) -> None:
    """For the retry of a failed batch: reels that have no file yet start again."""
    query = (
        update(Reel)
        .where(Reel.brand_id == brand_id, Reel.batch_id == batch_id, Reel.file_path.is_(None))
        .values(state="queued", error=None)
    )
    db.execute(query)


# ---------- Shots ----------

def get_all_shot_versions(db: Session, brand_id: int, batch_id: int) -> Sequence[Shot]:
    """Every version of every shot, the oldest first."""
    query = (
        select(Shot)
        .join(Reel, Reel.id == Shot.reel_id)
        .where(Shot.brand_id == brand_id, Reel.batch_id == batch_id)
        .order_by(Shot.version)
    )
    return db.scalars(query).all()


def get_first_shots(
    db: Session, brand_id: int, batch_id: int
) -> Sequence[Row[tuple[Shot, Reel, Product]]]:
    """What the director wrote at first, in the order of the reels, each with its reel and product."""
    query = (
        select(Shot, Reel, Product)
        .join(Reel, Reel.id == Shot.reel_id)
        .join(Product, Product.id == Reel.product_id)
        .where(Shot.brand_id == brand_id, Reel.batch_id == batch_id, Shot.version == 1)
        .order_by(Reel.rank, Shot.position)
    )
    return db.execute(query).all()


def get_latest_shots(db: Session, brand_id: int, reel_id: int) -> Sequence[Shot]:
    """The newest version of each position."""
    other_shot = aliased(Shot)
    newest_version = (
        select(func.max(other_shot.version))
        .where(other_shot.reel_id == Shot.reel_id, other_shot.position == Shot.position)
        .scalar_subquery()
    )
    query = (
        select(Shot)
        .where(
            Shot.brand_id == brand_id, Shot.reel_id == reel_id, Shot.version == newest_version
        )
        .order_by(Shot.position)
    )
    return db.scalars(query).all()


def get_shot_version(
    db: Session, brand_id: int, reel_id: int, position: int, version: int
) -> Shot | None:
    query = select(Shot).where(
        Shot.brand_id == brand_id,
        Shot.reel_id == reel_id,
        Shot.position == position,
        Shot.version == version,
    )
    return db.scalar(query)


def mark_unfinished_shots(db: Session, brand_id: int, reel_id: int) -> None:
    """Every shot that is not done now needs a person."""
    query = (
        update(Shot)
        .where(Shot.brand_id == brand_id, Shot.reel_id == reel_id, Shot.state != "done")
        .values(state="needs_person")
    )
    db.execute(query)


def count_shots_waiting_for_video(db: Session, brand_id: int, batch_id: int) -> int:
    """Shots of this batch that were granted video and have not booked it yet."""
    has_booked_video = (
        select(AiCall.id)
        .where(AiCall.shot_id == Shot.id, AiCall.purpose == "video", AiCall.units > 0)
        .exists()
    )
    query = (
        select(func.count(Shot.id))
        .join(Reel, Reel.id == Shot.reel_id)
        .where(
            Shot.brand_id == brand_id,
            Reel.batch_id == batch_id,
            Shot.version == 1,
            Shot.clip_no == 1,
            Shot.decision == "video",
            Shot.clip_path.is_(None),
            ~has_booked_video,
        )
    )
    return db.scalar(query)


def get_unfinished_redos_of_all_brands(db: Session) -> Sequence[Shot]:
    """Only for when the app starts. The newest shot of a reel is the one being redone."""
    newest_shot_id = (
        select(func.max(Shot.id))
        .where(Shot.reel_id == Reel.id)
        .correlate(Reel)
        .scalar_subquery()
    )
    query = (
        select(Shot)
        .join(Reel, Reel.id == Shot.reel_id)
        .where(Reel.redoing, Shot.version > 1, Shot.id == newest_shot_id)
    )
    return db.scalars(query).all()


# ---------- Critic ----------

def get_critic_results(
    db: Session, brand_id: int, batch_id: int
) -> Sequence[Row[tuple[CriticResult, Shot]]]:
    """The oldest first, each with the shot it is about."""
    query = (
        select(CriticResult, Shot)
        .join(Shot, Shot.id == CriticResult.shot_id)
        .join(Reel, Reel.id == Shot.reel_id)
        .where(CriticResult.brand_id == brand_id, Reel.batch_id == batch_id)
        .order_by(CriticResult.id)
    )
    return db.execute(query).all()


def add_critic_result(db: Session, brand_id: int, **values) -> None:
    """One result for each clip. If a restart checks a clip again, the first result stays."""
    query = insert(CriticResult).values(brand_id=brand_id, **values).on_conflict_do_nothing()
    db.execute(query)
