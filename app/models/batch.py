from sqlalchemy import ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Batch(Base):
    """planning -> directing -> budgeting -> making -> review, or failed."""
    __tablename__ = "batches"
    __table_args__ = (
        UniqueConstraint("brand_id", "idem_key"),
        Index("one_running_batch", "brand_id", unique=True, sqlite_where=text("state NOT IN ('review', 'failed')")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brands.id"))
    idem_key: Mapped[str]
    mode: Mapped[str]
    run: Mapped[int] = mapped_column(default=1)  # goes up when a person retries a failed batch
    state: Mapped[str]
    error: Mapped[str | None]
    started_at: Mapped[str]
    finished_at: Mapped[str | None]
