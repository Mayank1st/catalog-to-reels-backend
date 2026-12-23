"""The product on a clear background. Only the mask is ever changed, never the product's pixels.

A mask is a grey picture: white where the product is, black where the background is.
"""
import logging
import subprocess
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from app.core.config import settings

log = logging.getLogger("cutout")
_compile_lock = threading.Lock()


def cut_out(photo: Path) -> Path | None:
    """Cut the product out with macOS Vision. None means that it did not work: use `card`."""
    out = photo.with_suffix(".cut.png")
    if out.exists():
        return out

    try:
        image = _run_vision(photo)
    except (OSError, subprocess.SubprocessError) as error:
        error_name = type(error).__name__
        log.warning("no cut-out for %s (%s); using a photo card", photo.name, error_name)
        return None
    if image is None:
        log.warning("the cut-out of %s lost part of the product; using a photo card", photo.name)
        return None

    _save_png(image, photo, out)
    return out


def _run_vision(photo: Path) -> Image.Image | None:
    """Run our small Swift program, which asks macOS for the product's mask."""
    tool = settings.data_dir / "cutout"
    with _compile_lock:  # only the first thread builds the program
        if not tool.exists():
            source = Path(__file__).with_name("cutout.swift")
            command = ["swiftc", "-O", str(source), "-o", str(tool)]
            subprocess.run(command, check=True, capture_output=True, timeout=120)

    # Two products may share a photo, so each thread uses its own file name
    raw_path = photo.with_suffix(f".{threading.get_ident()}.raw.png")
    command = [str(tool), str(photo), str(raw_path)]
    subprocess.run(command, check=True, capture_output=True, timeout=60)
    with Image.open(photo) as photo_image, Image.open(raw_path) as raw_image:
        mask = raw_image.getchannel("A")
        result = checked_cut_out(photo_image.convert("RGB"), mask)
    raw_path.unlink()
    return result


def _save_png(image: Image.Image, photo: Path, out: Path) -> None:
    temporary_path = photo.with_suffix(f".{threading.get_ident()}.tmp.png")
    image.save(temporary_path)
    temporary_path.replace(out)


# ---------- The photo card ----------

def card(photo: Path) -> Path:
    """The untouched photo with round corners, for a product that cannot be cut out cleanly."""
    out = photo.with_suffix(".card.png")
    image = Image.open(photo).convert("RGB")
    image = image.crop(_find_product_area(image))

    corners = Image.new("L", image.size)
    radius = round(image.width * 0.05)
    ImageDraw.Draw(corners).rounded_rectangle((0, 0, *image.size), radius, fill=255)
    image.putalpha(corners)

    _save_png(image, photo, out)
    return out


def _find_product_area(image: Image.Image) -> tuple[int, int, int, int]:
    """The box around everything that differs from the background, with some room around it."""
    backdrop = Image.new("RGB", image.size, _get_backdrop_colour(image))
    difference = ImageChops.difference(image, backdrop).convert("L")
    product = _keep_above(difference, 24)
    left, top, right, bottom = product.getbbox() or (0, 0, *image.size)

    room = round(max(right - left, bottom - top) * 0.12)
    return (
        max(0, left - room),
        max(0, top - room),
        min(image.width, right + room),
        min(image.height, bottom + room),
    )


# ---------- Checking and repairing the mask ----------

def checked_cut_out(photo: Image.Image, mask: Image.Image) -> Image.Image | None:
    """The photo's own pixels inside the mask.

    None if the mask left out a large part of the product, or if it was only a guess.
    """
    solid_mask = _keep_above(mask, 127)
    is_product = np.asarray(solid_mask) > 0
    # Clearly outside: not the product, and not within 6 pixels of its edge
    is_outside = np.asarray(solid_mask.filter(ImageFilter.MaxFilter(13))) == 0
    is_edge = is_product & (np.asarray(solid_mask.filter(ImageFilter.MinFilter(9))) == 0)

    product_pixels = is_product.sum()
    share_of_photo = product_pixels / is_product.size
    if share_of_photo <= 0.03 or share_of_photo >= 0.9:
        return None  # it kept nearly nothing, or nearly everything

    # How much each pixel differs from the backdrop, for red, green and blue
    blurred = np.asarray(photo.filter(ImageFilter.BoxBlur(2))).astype(int)
    difference = blurred - _get_backdrop_colour(photo)

    # A shadow makes all three colours darker by the same amount. If they differ by unequal
    # amounts, the pixel has another tint, so it belongs to the product
    tint = difference.max(axis=2) - difference.min(axis=2)
    tinted_pixels_outside = (is_outside & (tint > 6)).sum()
    if tinted_pixels_outside > product_pixels * 0.01:
        return None  # a large part of the product was left out

    # White on near-white: if much of the edge looks like the backdrop, the mask was a guess
    edge_difference = np.abs(difference).max(axis=2)[is_edge]
    share_of_unclear_edge = (edge_difference < 14).mean()
    if share_of_unclear_edge > 0.3:
        return None

    lost = is_outside & (tint > 10)
    if lost.sum() > product_pixels * 0.0005:
        mask = _put_back(mask, lost)
    mask = _fill_small_holes(mask)
    mask = _smooth_edge(mask)

    photo.putalpha(mask)
    return photo.crop(_keep_above(mask, 8).getbbox())


def _get_backdrop_colour(photo: Image.Image) -> tuple[int, int, int]:
    """The colour near the top left corner, where a shop photo shows only background."""
    return photo.getpixel((2, 2))


def _keep_above(image: Image.Image, limit: int) -> Image.Image:
    """Every pixel above the limit becomes white, all others black."""
    return image.point(lambda value: 255 if value > limit else 0)


def _put_back(mask: Image.Image, lost: np.ndarray) -> Image.Image:
    """A small part of the product is missing: add it to the mask, and a little around it."""
    lost_mask = Image.fromarray(lost.astype(np.uint8) * 255)
    return ImageChops.lighter(mask, lost_mask.filter(ImageFilter.MaxFilter(15)))


def _fill_small_holes(mask: Image.Image) -> Image.Image:
    """A small hole is a pale detail, like a neck label, that was taken for background.
    A large one is a real gap, like the space inside a strap, and stays open.

    Done on a mask of a quarter of the size, because that is much faster.
    """
    product, background, small_hole = 255, 128, 64

    small = mask.resize((mask.width // 4, mask.height // 4))
    small = _keep_above(small, 127)
    small = ImageOps.expand(small, 1, 0)  # a black border, so that the background is one area
    ImageDraw.floodfill(small, (0, 0), background)
    product_size = small.histogram()[product]

    # Whatever is still black now is a hole. Colour one after the other, until none is left
    hole = _find_black_pixel(small)
    while hole is not None:
        filled_before = small.histogram()[small_hole]
        ImageDraw.floodfill(small, hole, small_hole)
        hole_size = small.histogram()[small_hole] - filled_before
        if hole_size > product_size * 0.004:  # too large, so it is a real gap
            ImageDraw.floodfill(small, hole, background)
        hole = _find_black_pixel(small)

    holes = small.point(lambda value: 255 if value == small_hole else 0)
    holes = holes.filter(ImageFilter.MaxFilter(3))
    holes = holes.crop((1, 1, small.width - 1, small.height - 1))  # without the border
    return ImageChops.lighter(mask, holes.resize(mask.size))


def _find_black_pixel(image: Image.Image) -> tuple[int, int] | None:
    black = image.point(lambda value: 255 if value == 0 else 0)
    box = black.getbbox()
    if box is None:
        return None
    left, top, right, _ = box
    for x in range(left, right):
        if image.getpixel((x, top)) == 0:
            return x, top
    return None


def _smooth_edge(mask: Image.Image) -> Image.Image:
    """The edge is bumpy on a pale product. Blur the mask, then make its edge sharp again."""
    blurred = mask.filter(ImageFilter.GaussianBlur(mask.width / 280))
    return blurred.point(lambda value: max(0, min(255, (value - 110) * 5)))
