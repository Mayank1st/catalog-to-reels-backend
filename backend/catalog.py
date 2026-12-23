"""Import a catalog from mock.shop or a CSV, saving each photo once. Also makes cut-outs."""
import csv
import hashlib
import io
import ipaddress
import json
import logging
import socket
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from . import config, db

log = logging.getLogger("catalog")
COLUMNS = ["id", "title", "description", "price", "currency", "tags", "image_url", "published_at"]
MAX_PHOTO = 25_000_000
MAX_ROWS = 500
QUERY = """{ products(first: 100) { nodes { id title description tags publishedAt availableForSale
  featuredImage { url } priceRange { minVariantPrice { amount currencyCode } } } } }"""


class BadCsv(Exception):
    pass


def begin(brand_id: int, source: str, load) -> bool:
    """Start an import in the background. False if one is already running. `load` returns (products, row errors)."""
    with db.write() as con:
        if con.execute("SELECT 1 FROM imports WHERE brand_id = ? AND state = 'running'", (brand_id,)).fetchone():
            return False
        con.execute("DELETE FROM imports WHERE brand_id = ?", (brand_id,))
        import_id = con.execute("INSERT INTO imports (brand_id, source, state) VALUES (?, ?, 'running')",
                                (brand_id, source)).lastrowid
    threading.Thread(target=_run, args=(brand_id, import_id, load), daemon=True).start()
    return True


def _run(brand_id: int, import_id: int, load) -> None:
    def fail(errors):
        db.update("imports", import_id, state="failed", errors=json.dumps(errors), finished_at=db.now())

    try:
        products, errors = load()
        db.update("imports", import_id, total=len(products))
        if errors:
            return fail(errors)
        with ThreadPoolExecutor(6) as pool:
            jobs = {pool.submit(_save, brand_id, import_id, p): p for p in products}
            for job in as_completed(jobs):
                try:
                    job.result()
                    db.run("UPDATE imports SET done = done + 1 WHERE id = ?", import_id)
                except Exception as e:
                    log.warning("photo failed: %s", e)
                    errors.append({"row": jobs[job]["row"], "message": f"{jobs[job]['title']}: the photo could not be saved"})
        if len(errors) == len(products):
            return fail(errors or [{"row": 0, "message": "the catalog is empty"}])
        with db.write() as con:
            con.execute("UPDATE products SET active = (import_id = ?) WHERE brand_id = ?", (import_id, brand_id))
            con.execute("UPDATE imports SET state = 'done', errors = ?, finished_at = ? WHERE id = ?",
                        (json.dumps(errors), db.now(), import_id))
    except Exception as e:
        log.exception("import failed")
        fail([{"row": 0, "message": f"The source could not be read ({type(e).__name__})."}])


def from_mock_shop() -> tuple[list[dict], list[dict]]:
    r = httpx.post("https://mock.shop/api", json={"query": QUERY}, timeout=30)
    r.raise_for_status()
    return parse_mock_shop(r.json()), []


def parse_mock_shop(reply: dict) -> list[dict]:
    return [{"row": i, "id": n["id"], "title": n["title"], "description": n["description"],
             "price": f"{Decimal(n['priceRange']['minVariantPrice']['amount']):.2f}",
             "currency": n["priceRange"]["minVariantPrice"]["currencyCode"], "tags": ",".join(n["tags"]),
             "image_url": n["featuredImage"]["url"] + "?width=1400", "published_at": n["publishedAt"], "available": n["availableForSale"]}
            for i, n in enumerate(reply["data"]["products"]["nodes"], 1) if n["featuredImage"]]


def parse_csv(data: bytes) -> tuple[list[dict], list[dict]]:
    """Return (products, row errors). Any bad row rejects the file, so nothing is half imported."""
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise BadCsv(f"Missing columns: {', '.join(missing)}")
        lines = list(reader)
    except (UnicodeDecodeError, csv.Error) as e:
        raise BadCsv("This is not a UTF-8 CSV file") from e
    if not 1 <= len(lines) <= MAX_ROWS:
        raise BadCsv(f"The file needs 1 to {MAX_ROWS} product rows")
    products, errors, seen = [], [], set()
    for number, line in enumerate(lines, 2):  # row 1 is the header
        p = {c: (line[c] or "").strip() for c in COLUMNS}
        problem = _row_problem(p, seen)
        if problem:
            errors.append({"row": number, "message": problem})
            continue
        seen.add(p["id"])
        products.append({**p, "row": number, "price": f"{Decimal(p['price']):.2f}", "currency": p["currency"].upper(), "available": True})
    return products, errors


def _row_problem(p: dict, seen: set) -> str | None:
    for c in ("id", "title", "price", "currency", "image_url", "published_at"):
        if not p[c]:
            return f"{c} is missing"
    if p["id"] in seen:
        return f"id {p['id']} appears twice"
    if len(p["title"]) > 120 or len(p["description"]) > 5000:
        return "title or description is too long"
    try:
        price = Decimal(p["price"])
        if not (price.is_finite() and 0 < price < 1_000_000):
            return "price must be above 0"
    except InvalidOperation:
        return "price is not a number"
    if not (len(p["currency"]) == 3 and p["currency"].isalpha()):
        return "currency must be a 3-letter code"
    if not p["image_url"].startswith("https://"):
        return "image_url must start with https://"
    try:
        date = datetime.fromisoformat(p["published_at"])
        p["published_at"] = db.stamp(date.astimezone(timezone.utc) if date.tzinfo else date)
    except ValueError:
        return "published_at is not a date"
    return None


def fetch_photo(url: str) -> bytes:
    """https only, public addresses only, no redirects, capped size: a CSV must not reach this machine's network."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("not an https address")
    for *_, address in socket.getaddrinfo(parts.hostname, 443):
        if not ipaddress.ip_address(address[0]).is_global:
            raise ValueError("not a public address")
    data = b""
    with httpx.stream("GET", url, timeout=30) as r:
        r.raise_for_status()
        if r.status_code != 200:
            raise ValueError(f"HTTP {r.status_code}")
        for chunk in r.iter_bytes():
            data += chunk
            if len(data) > MAX_PHOTO:
                raise ValueError("photo is too large")
    return data


def _save(brand_id: int, import_id: int, p: dict) -> None:
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(fetch_photo(p["image_url"]))))
    width, height = image.size
    image.thumbnail((1400, 1400))
    if image.mode != "RGB":  # clear areas become white, not black
        image = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image).convert("RGB")
    digest = hashlib.sha256(image.tobytes()).hexdigest()[:16]
    path = config.DATA / "photos" / str(brand_id) / f"{digest}.jpg"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
        image.save(tmp, "JPEG", quality=92)
        tmp.replace(path)
    db.run("""INSERT INTO products (brand_id, source_id, title, description, price, currency, tags, published_at, available,
                photo_path, photo_hash, photo_size, cutout_path, import_id, active) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
              ON CONFLICT (brand_id, source_id) DO UPDATE SET title = excluded.title, description = excluded.description,
                price = excluded.price, currency = excluded.currency, tags = excluded.tags, published_at = excluded.published_at,
                available = excluded.available, photo_path = excluded.photo_path, photo_hash = excluded.photo_hash,
                photo_size = excluded.photo_size, import_id = excluded.import_id,
                cutout_path = excluded.cutout_path""",
           brand_id, p["id"], p["title"], p["description"], p["price"], p["currency"], p["tags"], p["published_at"],
           int(p["available"]), str(path), digest, f"{width}x{height}", str(cut_out(path) or card(path)), import_id)


_compiling = threading.Lock()


def cut_out(photo: Path) -> Path | None:
    """The product on a clear background, found by macOS Vision. None means: use `card`."""
    tool, out, raw = config.DATA / "cutout", photo.with_suffix(".cut.png"), photo.with_suffix(f".{threading.get_ident()}.raw.png")  # two products may share a photo
    if out.exists():
        return out
    try:
        with _compiling:
            if not tool.exists():
                subprocess.run(["swiftc", "-O", str(config.ROOT / "backend" / "cutout.swift"), "-o", str(tool)], check=True, capture_output=True, timeout=120)
        subprocess.run([str(tool), str(photo), str(raw)], check=True, capture_output=True, timeout=60)
        with Image.open(photo) as p, Image.open(raw) as r:
            image = checked_cut_out(p.convert("RGB"), r.getchannel("A"))
        raw.unlink()
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("no cut-out for %s (%s); using a photo card", photo.name, type(e).__name__)
        return None
    if image is None:
        log.warning("the cut-out of %s lost part of the product; using a photo card", photo.name)
        return None
    tmp = photo.with_suffix(f".{threading.get_ident()}.tmp.png")
    image.save(tmp)
    tmp.replace(out)
    return out


def card(photo: Path) -> Path:
    """The untouched photo cropped to the product, with round corners: for a product that cannot be cut out cleanly."""
    image, out = Image.open(photo).convert("RGB"), photo.with_suffix(".card.png")
    differs = ImageChops.difference(image, Image.new("RGB", image.size, image.getpixel((2, 2)))).convert("L").point(lambda v: 255 if v > 24 else 0)
    l, t, r, b = differs.getbbox() or (0, 0, *image.size)
    pad = round(max(r - l, b - t) * 0.12)
    image = image.crop((max(0, l - pad), max(0, t - pad), min(image.width, r + pad), min(image.height, b + pad)))
    corners = Image.new("L", image.size)
    ImageDraw.Draw(corners).rounded_rectangle((0, 0, *image.size), round(image.width * 0.05), fill=255)
    image.putalpha(corners)
    tmp = photo.with_suffix(f".{threading.get_ident()}.tmp.png")
    image.save(tmp)
    tmp.replace(out)
    return out


def checked_cut_out(photo: Image.Image, mask: Image.Image) -> Image.Image | None:
    """The photo's own pixels inside the mask, or None if the mask left out part of the product, or may have."""
    solid = mask.point(lambda a: 255 if a > 127 else 0)
    product, outside = np.asarray(solid) > 0, np.asarray(solid.filter(ImageFilter.MaxFilter(13))) == 0
    area = product.sum()
    if not 0.03 < area / product.size < 0.9:
        return None  # it kept nearly nothing or nearly everything
    # How far each pixel is from the backdrop. Shadows are only darker, so a pixel with another tint is product
    away = np.asarray(photo.filter(ImageFilter.BoxBlur(2))).astype(int) - photo.getpixel((2, 2))
    tint = away.max(axis=2) - away.min(axis=2)
    if (outside & (tint > 6)).sum() > area * 0.01:
        return None
    # White on near-white: if much of the outline looks like the backdrop, the mask was a guess
    edge = product & (np.asarray(solid.filter(ImageFilter.MinFilter(9))) == 0)
    if (np.abs(away).max(axis=2)[edge] < 14).mean() > 0.3:
        return None
    lost = outside & (tint > 10)
    if lost.sum() > area * 0.0005:  # a small part is missing: put it back
        mask = ImageChops.lighter(mask, Image.fromarray(lost.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(15)))

    # Small holes are pale details, like a neck label, that were taken for background. Large ones are real gaps, like a strap.
    small = mask.resize((mask.width // 4, mask.height // 4)).point(lambda a: 255 if a > 127 else 0)
    small = ImageOps.expand(small, 1, 0)
    ImageDraw.floodfill(small, (0, 0), 128)
    whole = small.histogram()[255]
    while hole := small.point(lambda v: 255 if v == 0 else 0).getbbox():
        x = next(x for x in range(hole[0], hole[2]) if small.getpixel((x, hole[1])) == 0)
        before = small.histogram()[64]
        ImageDraw.floodfill(small, (x, hole[1]), 64)
        if small.histogram()[64] - before > whole * 0.004:
            ImageDraw.floodfill(small, (x, hole[1]), 128)
    filled = small.point(lambda v: 255 if v == 64 else 0).filter(ImageFilter.MaxFilter(3)).crop((1, 1, small.width - 1, small.height - 1))
    mask = ImageChops.lighter(mask, filled.resize(mask.size))

    # Smooth the outline, which is bumpy on a pale product. Only the mask changes, never the product's pixels
    mask = mask.filter(ImageFilter.GaussianBlur(mask.width / 280)).point(lambda a: max(0, min(255, (a - 110) * 5)))
    photo.putalpha(mask)
    return photo.crop(mask.point(lambda a: 255 if a > 8 else 0).getbbox())
