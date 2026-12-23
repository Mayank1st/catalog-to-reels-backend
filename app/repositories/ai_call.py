"""The ledger's rows. Sums over a model cover all brands, because the provider's limits do too."""
from sqlalchemy import Row, case, func, select
from sqlalchemy.orm import Session

from app.models import AiCall

TOTAL_UNITS = func.coalesce(func.sum(AiCall.units), 0)  # 0 when there are no rows


def get_by_key(db: Session, idem_key: str) -> AiCall | None:
    return db.scalar(select(AiCall).where(AiCall.idem_key == idem_key))


def sum_units_since(db: Session, model: str, since: str) -> float:
    query = select(TOTAL_UNITS).where(AiCall.model == model, AiCall.started_at > since)
    return db.scalar(query)


def sum_units_of_batch(db: Session, brand_id: int, batch_id: int, purpose: str) -> float:
    query = select(TOTAL_UNITS).where(
        AiCall.brand_id == brand_id, AiCall.batch_id == batch_id, AiCall.purpose == purpose
    )
    return db.scalar(query)


def get_usage_since(db: Session, model: str, since: str) -> Row:
    """One row: `booked` units, how many of them are still `reserved`, and when the `oldest` was booked."""
    units_still_open = case((AiCall.state.in_(["reserved", "submitted"]), AiCall.units))
    start_if_it_cost_something = case((AiCall.units > 0, AiCall.started_at))
    query = select(
        TOTAL_UNITS.label("booked"),
        func.coalesce(func.sum(units_still_open), 0).label("reserved"),
        func.min(start_if_it_cost_something).label("oldest"),
    ).where(AiCall.model == model, AiCall.started_at > since)
    return db.execute(query).one()
