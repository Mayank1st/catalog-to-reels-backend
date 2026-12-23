from sqlalchemy import JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Reel(Base):
    __tablename__ = "reels"
    __table_args__ = (UniqueConstraint("batch_id", "product_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int]
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    rank: Mapped[int]
    reason: Mapped[str]
    state: Mapped[str] = mapped_column(default="queued")
    error: Mapped[str | None]
    redoing: Mapped[bool] = mapped_column(default=False)
    file_path: Mapped[str | None]
    file_version: Mapped[int] = mapped_column(default=0)


class Shot(Base):
    """One version of one shot. A redo adds a version and leaves the earlier ones as they were."""
    __tablename__ = "shots"
    __table_args__ = (UniqueConstraint("reel_id", "position", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int]
    reel_id: Mapped[int] = mapped_column(ForeignKey("reels.id"))
    position: Mapped[int]
    version: Mapped[int] = mapped_column(default=1)
    # From the director
    role: Mapped[str]
    seconds: Mapped[float]
    on_screen_text: Mapped[str]
    voice_over: Mapped[str]
    motion_prompt: Mapped[str]
    cheap_motion: Mapped[str]
    # From the budget agent, except `decision`, which is code's
    motion_value: Mapped[int | None]
    drift_risk: Mapped[int | None]
    want: Mapped[str | None]
    decision: Mapped[str | None]
    decision_reason: Mapped[str | None]
    # From the worker
    state: Mapped[str] = mapped_column(default="planned")
    attempt: Mapped[int] = mapped_column(default=1)
    retry_at: Mapped[str | None]
    note: Mapped[str | None]
    comment: Mapped[str | None]
    clip_no: Mapped[int] = mapped_column(default=1)
    clip_path: Mapped[str | None]
    voice_path: Mapped[str | None]
    words: Mapped[list[dict] | None] = mapped_column(JSON(none_as_null=True))
