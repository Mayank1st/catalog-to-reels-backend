"""The ledger's rows. The sums over a model are over all brands, because the provider's limits are too."""
from sqlalchemy import Row, case, func, select
from sqlalchemy.orm import Session

from app.models import AiCall

BOOKED = func.coalesce(func.sum(AiCall.units), 0)


def by_key(db: Session, idem_key: str) -> AiCall | None:
    return db.scalar(select(AiCall).where(AiCall.idem_key == idem_key))


def units_since(db: Session, model: str, since: str) -> float:
    return db.scalar(select(BOOKED).where(AiCall.model == model, AiCall.started_at > since))


def units_of_batch(db: Session, brand_id: int, batch_id: int, purpose: str) -> float:
    return db.scalar(select(BOOKED).where(AiCall.brand_id == brand_id, AiCall.batch_id == batch_id, AiCall.purpose == purpose))


def usage_since(db: Session, model: str, since: str) -> Row:
    """Units booked, the part of them still open, and when the oldest was booked."""
    still_open = case((AiCall.state.in_(["reserved", "submitted"]), AiCall.units))
    return db.execute(select(BOOKED.label("booked"), func.coalesce(func.sum(still_open), 0).label("reserved"),
                             func.min(case((AiCall.units > 0, AiCall.started_at))).label("oldest"))
                      .where(AiCall.model == model, AiCall.started_at > since)).one()
