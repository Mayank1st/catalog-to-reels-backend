"""Shared by the scripts: the app's own ledger, under a brand nobody can log in to, so live calls count against the same limits."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import config, db  # noqa: E402,F401
from backend.ledger import Scope  # noqa: E402

db.init()

# The live scripts share one product, so one_reel.py can reuse the clip from check_providers.py. Its photo cuts out cleanly.
PHOTO = ROOT / "fixtures" / "photos" / "canvas-sneakers.jpg"
PRODUCT = {"title": "Canvas Sneakers", "price": "40.00", "currency": "CAD", "tags": "accessories, men, shoes",
           "description": "These high-quality canvas sneakers offer a comfortable fit and superior breathability, thanks to their cushioning"
                          " midsoles and durable construction."}
CLIP = config.DATA / "check" / "clip.mp4"


def script_brand() -> int:
    with db.write() as con:
        row = (con.execute("SELECT id FROM brands WHERE name = 'scripts'").fetchone()
               or con.execute("INSERT INTO brands (name) VALUES ('scripts') RETURNING id").fetchone())
        return row[0]


def scope(target: str) -> Scope:
    """A new key each run, so a script always really calls."""
    return Scope(script_brand(), 0, f"{target}:{db.now()}")
