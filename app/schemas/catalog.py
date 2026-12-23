from typing import Literal

from pydantic import BaseModel, Field


class ProductOut(BaseModel):
    id: str
    title: str
    price: str
    currency: str
    available_for_sale: bool
    published_at: str
    photo_url: str
    cutout_url: str | None


class RowError(BaseModel):
    row: int
    message: str


class ImportOut(BaseModel):
    source: str
    state: Literal["running", "done", "failed"]
    done: int
    total: int
    errors: list[RowError]
    finished_at: str | None


class Catalog(BaseModel):
    products: list[ProductOut]
    last_import: ImportOut | None = Field(serialization_alias="import")


class ImportStarted(BaseModel):
    state: Literal["running"] = "running"
