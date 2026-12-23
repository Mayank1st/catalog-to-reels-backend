"""Shared by the scripts: one demo product, and calls through the app's own ledger.

The calls belong to a brand nobody can log in to, so they count against the same daily limits.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.core.clock import now  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.init import init_database  # noqa: E402
from app.db.session import write  # noqa: E402
from app.models import Batch, Brand  # noqa: E402
from app.workers.ledger_caller import make_caller  # noqa: E402

init_database()

# The scripts share one product, so one_reel.py can use the clip from check_providers.py
PHOTO = ROOT / "fixtures" / "photos" / "canvas-sneakers.jpg"
PRODUCT = {
    "title": "Canvas Sneakers",
    "price": "40.00",
    "currency": "CAD",
    "tags": "accessories, men, shoes",
    "description": (
        "These high-quality canvas sneakers offer a comfortable fit and superior breathability, "
        "thanks to their cushioning midsoles and durable construction."
    ),
}
CLIP = settings.data_dir / "check" / "clip.mp4"


def get_script_brand_id() -> int:
    with write() as db:
        brand = db.scalar(select(Brand).where(Brand.name == "scripts"))
        if brand is None:
            brand = Brand(name="scripts")
            db.add(brand)
    return brand.id


def make_target(name: str) -> str:
    """The time makes the duplicate key new on each run, so a script always really calls."""
    return f"{name}:{now()}"


def make_script_caller(name: str):
    """For the agents: a function that makes AI calls through the ledger."""
    batch = Batch(id=0, brand_id=get_script_brand_id(), run=1)  # not saved; it only holds the ids
    return make_caller(batch, make_target(name))
