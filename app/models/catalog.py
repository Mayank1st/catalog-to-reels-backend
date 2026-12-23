from sqlalchemy import JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Import(Base):
    """The last import of each brand."""
    __tablename__ = "imports"
    __table_args__ = {"sqlite_autoincrement": True}  # an id is never used again, because products point at it

    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brands.id"), unique=True)
    source: Mapped[str]
    state: Mapped[str]  # running, done, failed
    done: Mapped[int] = mapped_column(default=0)
    total: Mapped[int] = mapped_column(default=0)
    errors: Mapped[list[dict]] = mapped_column(JSON, default=list)
    finished_at: Mapped[str | None]


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("brand_id", "source_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brands.id"))
    source_id: Mapped[str]
    title: Mapped[str]
    description: Mapped[str]
    price: Mapped[str]
    currency: Mapped[str]
    tags: Mapped[str]
    published_at: Mapped[str]
    available: Mapped[bool]
    photo_path: Mapped[str]
    photo_hash: Mapped[str]
    photo_size: Mapped[str]
    cutout_path: Mapped[str | None]
    import_id: Mapped[int]
    active: Mapped[bool] = mapped_column(default=True)  # in the brand's newest finished import
