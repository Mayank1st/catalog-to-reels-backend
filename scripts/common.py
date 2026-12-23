"""Shared by the scripts: the app's own ledger, under a brand nobody can log in to, so live calls count against the same limits."""
import sys
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.core.clock import now  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.init import init  # noqa: E402
from app.db.session import write  # noqa: E402
from app.models import Brand  # noqa: E402
from app.services import ledger  # noqa: E402

init()

# The live scripts share one product, so one_reel.py can reuse the clip from check_providers.py. Its photo cuts out cleanly.
PHOTO = ROOT / "fixtures" / "photos" / "canvas-sneakers.jpg"
PRODUCT = {"title": "Canvas Sneakers", "price": "40.00", "currency": "CAD", "tags": "accessories, men, shoes",
           "description": "These high-quality canvas sneakers offer a comfortable fit and superior breathability, thanks to their cushioning"
                          " midsoles and durable construction."}
CLIP = settings.data_dir / "check" / "clip.mp4"


def script_brand() -> int:
    with write() as db:
        brand = db.scalar(select(Brand).where(Brand.name == "scripts")) or Brand(name="scripts")
        db.add(brand)
    return brand.id


def caller(target: str):
    """The ledger's `call` under a new key each run, so a script always really calls."""
    return partial(ledger.call, ledger.Scope(script_brand(), 0, f"{target}:{now()}"))
