from sqlalchemy import JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CriticResult(Base):
    """One verdict on one clip. Earlier verdicts are kept. No verdict means the critic did not answer."""
    __tablename__ = "critic_results"
    __table_args__ = (UniqueConstraint("shot_id", "attempt"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int]
    shot_id: Mapped[int] = mapped_column(ForeignKey("shots.id"))
    attempt: Mapped[int]
    clip_kind: Mapped[str]
    verdict: Mapped[str | None]
    shape_ok: Mapped[bool | None]
    colour_ok: Mapped[bool | None]
    logo_text_ok: Mapped[bool | None]
    added_objects: Mapped[list[str]] = mapped_column(JSON, default=list)
    issue: Mapped[str | None]
    frames: Mapped[list[str]] = mapped_column(JSON)
    checked_at: Mapped[str]
