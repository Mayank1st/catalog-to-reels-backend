from typing import Literal

from pydantic import BaseModel, Field


class ProductResponse(BaseModel):
    id: str
    title: str
    price: str
    currency: str
    available_for_sale: bool
    published_at: str
    photo_url: str
    cutout_url: str | None


class RowError(BaseModel):
    """One bad row of an import, with its row number in the file."""

    row: int
    message: str


class ImportResponse(BaseModel):
    source: str
    state: Literal["running", "done", "failed"]
    done: int
    total: int
    errors: list[RowError]
    finished_at: str | None


class CatalogResponse(BaseModel):
    products: list[ProductResponse]
    # `import` is a reserved word in Python, so the field has another name here
    last_import: ImportResponse | None = Field(serialization_alias="import")


class ImportStartedResponse(BaseModel):
    state: Literal["running"] = "running"


class ImportedProduct(BaseModel):
    """One product as it comes from mock.shop or from a CSV, before it is saved."""

    row: int
    id: str
    title: str
    description: str
    price: str
    currency: str
    tags: str
    image_url: str
    published_at: str
    available: bool
