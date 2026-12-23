"""The product on a clear background. Only the mask is ever changed, never the product's pixels."""
import logging
import subprocess
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from app.core.config import settings

log = logging.getLogger("cutout")
_compiling = threading.Lock()


def cut_out(photo: Path) -> Path | None:
    """The product on a clear background, found by macOS Vision. None means: use `card`."""
    tool, out, raw = settings.data_dir / "cutout", photo.with_suffix(".cut.png"), photo.with_suffix(f".{threading.get_ident()}.raw.png")  # two products may share a photo
    if out.exists():
        return out
    try:
        with _compiling:
            if not tool.exists():
                subprocess.run(["swiftc", "-O", str(Path(__file__).with_name("cutout.swift")), "-o", str(tool)], check=True, capture_output=True, timeout=120)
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
