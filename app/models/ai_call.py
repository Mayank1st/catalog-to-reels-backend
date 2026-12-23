from sqlalchemy import JSON, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AiCall(Base):
    """One table for the call log (R7), duplicate protection (R2) and the budget (R3)."""
    __tablename__ = "ai_calls"
    __table_args__ = (Index("calls_by_model", "model", "started_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    idem_key: Mapped[str] = mapped_column(unique=True)
    brand_id: Mapped[int]
    batch_id: Mapped[int | None]
    shot_id: Mapped[int | None]
    purpose: Mapped[str]
    provider: Mapped[str]
    model: Mapped[str]
    attempt: Mapped[int]
    state: Mapped[str]  # reserved, submitted, succeeded, failed, lost
    provider_job_id: Mapped[str | None]
    result_url: Mapped[str | None]
    unit: Mapped[str]
    units: Mapped[float]
    tokens: Mapped[int | None]
    cost_usd: Mapped[float] = mapped_column(default=0)
    started_at: Mapped[str]
    ended_at: Mapped[str | None]
    result: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    error: Mapped[str | None]
