"""Reads and checks a product CSV. Any bad row rejects the whole file, so nothing is half imported."""
import csv
import io
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from app.core.clock import stamp
from app.core.exceptions import Invalid
from app.schemas.catalog import ImportedProduct, RowError

COLUMNS = [
    "id",
    "title",
    "description",
    "price",
    "currency",
    "tags",
    "image_url",
    "published_at",
]
REQUIRED_COLUMNS = ["id", "title", "price", "currency", "image_url", "published_at"]
MAX_ROWS = 500


class BadRow(Exception):
    """This row cannot be used. The message is shown to the person."""


def parse_csv(data: bytes) -> tuple[list[ImportedProduct], list[RowError]]:
    rows = _read_rows(data)
    products = []
    errors = []
    seen_ids = set()

    for row_number, row in enumerate(rows, start=2):  # row 1 is the header
        try:
            product = _parse_row(row_number, row, seen_ids)
        except BadRow as problem:
            errors.append(RowError(row=row_number, message=str(problem)))
            continue
        seen_ids.add(product.id)
        products.append(product)

    return products, errors


def _read_rows(data: bytes) -> list[dict]:
    try:
        text = data.decode("utf-8-sig")  # "-sig" also accepts the hidden mark Excel puts first
        reader = csv.DictReader(io.StringIO(text))
        header = reader.fieldnames or []
        missing = [column for column in COLUMNS if column not in header]
        if missing:
            raise Invalid(f"Missing columns: {', '.join(missing)}")
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error) as error:
        raise Invalid("This is not a UTF-8 CSV file") from error

    if len(rows) < 1 or len(rows) > MAX_ROWS:
        raise Invalid(f"The file needs 1 to {MAX_ROWS} product rows")
    return rows


def _parse_row(row_number: int, row: dict, seen_ids: set[str]) -> ImportedProduct:
    values = {}
    for column in COLUMNS:
        values[column] = (row[column] or "").strip()

    for column in REQUIRED_COLUMNS:
        if not values[column]:
            raise BadRow(f"{column} is missing")
    if values["id"] in seen_ids:
        raise BadRow(f"id {values['id']} appears twice")
    if len(values["title"]) > 120 or len(values["description"]) > 5000:
        raise BadRow("title or description is too long")

    price = _parse_price(values["price"])
    currency = _parse_currency(values["currency"])
    if not values["image_url"].startswith("https://"):
        raise BadRow("image_url must start with https://")
    published_at = _parse_date(values["published_at"])

    return ImportedProduct(
        row=row_number,
        id=values["id"],
        title=values["title"],
        description=values["description"],
        price=price,
        currency=currency,
        tags=values["tags"],
        image_url=values["image_url"],
        published_at=published_at,
        available=True,  # a CSV has no column for this
    )


def _parse_price(text: str) -> str:
    try:
        price = Decimal(text)
    except InvalidOperation as error:
        raise BadRow("price is not a number") from error
    if not price.is_finite() or price <= 0 or price >= 1_000_000:
        raise BadRow("price must be above 0")
    return f"{price:.2f}"


def _parse_currency(text: str) -> str:
    if len(text) != 3 or not text.isalpha():
        raise BadRow("currency must be a 3-letter code")
    return text.upper()


def _parse_date(text: str) -> str:
    try:
        date = datetime.fromisoformat(text)
    except ValueError as error:
        raise BadRow("published_at is not a date") from error
    if date.tzinfo is not None:
        date = date.astimezone(timezone.utc)
    return stamp(date)
