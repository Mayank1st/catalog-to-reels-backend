"""The coloured set and the product on it.

The product's own pixels are only moved and scaled, never repainted. The frontend draws the same
picture with the same numbers (color.ts and reel-layout.ts), so its preview matches the reel.
"""
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from app.media.colour import oklch_to_rgb, rgb_to_oklab

W = 1080  # width of a reel
H = 1920  # height of a reel
FPS = 30

# Where the product goes in each shot: left, top, right, bottom, as parts of the frame.
# The hook is a close-up, so it is wider than the frame. The others fit inside.
SPACE = {
    "hook": (-0.25, 0.31, 1.25, 0.74),
    "hero": (0.06, 0.305, 0.94, 0.65),
    "cta": (0.12, 0.07, 0.88, 0.36),
}

EXTRA_WIDTH = 80  # the background is wider than the frame, so its light can move sideways
SHADOW_ROOM = 140  # pixels around the product, so its shadow is not cut off


@dataclass
class Look:
    hue_turn: float  # how far the set's colour is from the product's, in degrees
    centred: bool  # text in the middle, or on the left
    shape: str  # behind the product on the cta


# They take turns by rank, so five reels in a row do not look like one template
LOOKS = [
    Look(hue_turn=0, centred=False, shape="disc"),
    Look(hue_turn=-150, centred=True, shape="arch"),
    Look(hue_turn=-60, centred=False, shape="band"),
]


@dataclass
class Camera:
    """Where the product is at one moment of a camera move."""

    scale: float = 1
    right: float = 0  # pixels
    down: float = 0  # pixels
    turn: float = 0  # degrees


class Stage:
    """One product on the set of one shot. `frame` gives the picture at any moment."""

    def __init__(self, picture: Path, role: str, rank: int = 1):
        image = Image.open(picture).convert("RGBA")
        look = LOOKS[(rank - 1) % len(LOOKS)]
        hue, chroma, is_light = _measure_colour(image)

        self.role = role
        self.centred = look.centred
        self.shape = look.shape
        self.hue = (hue + look.hue_turn) % 360
        self.chroma = chroma
        self.is_light = is_light  # a light product gets a dark set, and the other way round

        if is_light:
            self.ink = (255, 255, 255)
            self.price_ink = self._colour(0.25)
        else:
            self.ink = self._colour(0.2, strength=0.5)
            self.price_ink = self._colour(0.92)

        self.background = self._draw_background()
        self._place_product(image)

    def _colour(self, lightness: float, strength: float = 1) -> tuple[int, int, int]:
        """The set's own colour, lighter or darker. A lower strength makes it greyer."""
        return oklch_to_rgb(lightness, self.chroma * strength, self.hue)

    # ---------- The background ----------

    def _draw_background(self) -> Image.Image:
        if self.role == "hook":
            picture = self._draw_lit_wall()
        elif self.role == "hero":
            picture = self._draw_studio_floor()
        else:
            picture = self._draw_shape()

        # A little noise hides the stripes that a smooth change of colour would show in a video
        picture += np.random.default_rng(1).uniform(-1.2, 1.2, picture.shape)
        return Image.fromarray(np.clip(picture, 0, 255).astype(np.uint8))

    def _colour_array(self, lightness: float, strength: float = 1) -> np.ndarray:
        return np.array(self._colour(lightness, strength), dtype=np.float32)

    def _draw_lit_wall(self) -> np.ndarray:
        """Hook: a wall with a light at the top left."""
        if self.is_light:
            top, bottom, spot = 0.4, 0.3, 0.58
        else:
            top, bottom, spot = 0.86, 0.72, 0.95

        x, y, width = _get_grid()
        wall = _mix(self._colour_array(top), self._colour_array(bottom), y / H)
        distance = np.hypot((x - width * 0.2) / (width * 0.9), (y - H * 0.3) / (H * 0.45))
        return _mix(wall, self._colour_array(spot, 0.9), 1 - distance)

    def _draw_studio_floor(self) -> np.ndarray:
        """Hero: a wall with a light behind the product, and a floor below it."""
        if self.is_light:
            top, spot, floor = 0.47, 0.7, 0.36
        else:
            top, spot, floor = 0.77, 0.93, 0.66

        x, y, width = _get_grid()
        wall = _mix(self._colour_array(top), self._colour_array(top + 0.06), y / (H * 0.6))
        distance = np.hypot((x - width / 2) / (width * 0.68), (y - H * 0.5) / (H * 0.4))
        wall = _mix(wall, self._colour_array(spot, 0.9), 1 - distance)

        # The floor starts at 60% of the height. Its first quarter is a soft change from the wall
        depth = (y / H - 0.6) / 0.4
        floor_light = self._colour_array(floor + 0.06)
        floor_dark = self._colour_array(floor - 0.1, 0.7)
        soft_edge = _mix(wall, floor_light, depth / 0.26)
        front = _mix(floor_light, floor_dark, (depth - 0.26) / 0.74)
        return np.where(depth[..., None] < 0.26, soft_edge, front)

    def _draw_shape(self) -> np.ndarray:
        """Cta: a disc, an arch or a band behind the product."""
        if self.is_light:
            wall, shape = 0.34, 0.58
        else:
            wall, shape = 0.93, 0.78

        x, y, width = _get_grid()
        _, space_top, _, space_bottom = SPACE["cta"]
        across = np.abs(x - width / 2)
        down = y - H * (space_top + space_bottom) / 2
        radius = W * 0.37

        # `inside` is above 0 inside the shape, and below 0 outside
        if self.shape == "disc":
            inside = radius - np.hypot(across, down)
        elif self.shape == "arch":
            round_top = radius - np.hypot(across, np.minimum(down, 0))
            flat_bottom = H * 0.37 - y
            inside = np.minimum(round_top, flat_bottom)
        else:
            inside = W * 0.24 - np.abs(down)
        return _mix(self._colour_array(wall, 0.6), self._colour_array(shape), inside)

    # ---------- The product ----------

    def _place_product(self, image: Image.Image) -> None:
        """Size the product for its space and give it a shadow."""
        left, top, right, bottom = SPACE[self.role]
        self.space_width = right * W - left * W
        self.space_height = bottom * H - top * H
        self.centre_x = (left * W + right * W) / 2
        self.centre_y = (top * H + bottom * H) / 2

        scale = self.space_width / image.width
        if self.role != "hook":  # the close-up may run off the bottom, the others must fit
            scale = min(scale, self.space_height / image.height)
        new_size = (round(image.width * scale), round(image.height * scale))
        image = image.resize(new_size, Image.Resampling.LANCZOS)

        self.product = _add_shadow(image)
        self.product_x = self.centre_x - image.width / 2 - SHADOW_ROOM
        # A very tall product starts at the top of its space
        product_top = max(top * H, self.centre_y - image.height / 2)
        self.product_y = product_top - SHADOW_ROOM

    # ---------- One frame ----------

    def frame(self, move: str = "still", progress: float = 0) -> Image.Image:
        """The picture at one moment of a camera move. `progress` goes from 0 to 1."""
        eased = progress * progress * (3 - 2 * progress)  # starts and stops slowly
        camera = self._get_camera(move, eased)

        light_shift = 0
        if move != "still":
            light_shift = _between(-30, 30, eased)
        left = round(EXTRA_WIDTH / 2 + light_shift)
        picture = self.background.crop((left, 0, left + W, H))

        product = self._move_product(camera)
        picture.paste(product, (0, 0), product)  # the second `product` is its transparency
        return picture

    def _get_camera(self, move: str, eased: float) -> Camera:
        if move == "still":
            return Camera()
        if move == "zoom_in":
            return Camera(scale=_between(0.94, 1.1, eased))
        if move == "zoom_out":
            return Camera(scale=_between(1.1, 0.95, eased))
        if move == "pan":
            return Camera(scale=1.03, right=_between(0.03, -0.03, eased) * self.space_width)
        if move == "parallax":
            return Camera(
                scale=_between(0.98, 1.05, eased),
                right=_between(0.025, -0.025, eased) * self.space_width,
                down=_between(0.015, -0.015, eased) * self.space_height,
                turn=_between(-2.5, 2.5, eased),
            )
        raise ValueError(f"unknown camera move: {move}")

    def _move_product(self, camera: Camera) -> Image.Image:
        """The product on a clear frame: scaled and turned around its centre, then moved.

        Pillow asks the question backwards: for a pixel (x, y) of the new frame, which pixel of the
        product goes there? So we divide by the scale and turn the other way.
            product x = a * x + b * y + c
            product y = d * x + e * y + f
        """
        angle = math.radians(camera.turn)
        cos = math.cos(angle) / camera.scale
        sin = math.sin(angle) / camera.scale
        new_centre_x = self.centre_x + camera.right
        new_centre_y = self.centre_y + camera.down

        a = cos
        b = sin
        c = self.centre_x - self.product_x - cos * new_centre_x - sin * new_centre_y
        d = -sin
        e = cos
        f = self.centre_y - self.product_y + sin * new_centre_x - cos * new_centre_y
        return self.product.transform(
            (W, H), Image.Transform.AFFINE, (a, b, c, d, e, f), Image.Resampling.BICUBIC
        )


# ---------- Small helpers ----------

def _measure_colour(image: Image.Image) -> tuple[float, float, bool]:
    """The product's main hue, how strong its colour is, and whether it is light."""
    pixels = np.asarray(image.resize((48, 48)), dtype=float).reshape(-1, 4)
    is_solid = pixels[:, 3] >= 200
    is_white = (pixels[:, :3] > 238).all(axis=1)
    pixels = pixels[is_solid & ~is_white][:, :3]
    if len(pixels) == 0:  # a white product
        return 330, 0.1, True

    oklab = rgb_to_oklab(pixels)
    lightness, a, b = oklab[:, 0], oklab[:, 1], oklab[:, 2]
    # Strong colours count more than grey ones
    weight = np.hypot(a, b)
    total_weight = weight.sum() or 1
    mean_a = (a * weight).sum() / total_weight
    mean_b = (b * weight).sum() / total_weight

    hue = math.degrees(math.atan2(mean_b, mean_a)) % 360
    chroma = math.hypot(mean_a, mean_b) * 1.6
    chroma = min(0.17, max(0.1, chroma))
    is_light = bool(lightness.mean() > 0.68)
    return hue, chroma, is_light


def _add_shadow(image: Image.Image) -> Image.Image:
    """The product with a soft shadow a little below it."""
    size = (image.width + 2 * SHADOW_ROOM, image.height + 2 * SHADOW_ROOM)
    shadow = Image.new("L", size)
    faint_outline = image.getchannel("A").point(lambda value: value * 0.38)
    shadow.paste(faint_outline, (SHADOW_ROOM, SHADOW_ROOM + 54))
    shadow = shadow.filter(ImageFilter.GaussianBlur(43))

    result = Image.new("RGBA", size)  # black, and clear
    result.putalpha(shadow)
    result.alpha_composite(image, (SHADOW_ROOM, SHADOW_ROOM))
    return result


def _get_grid() -> tuple[np.ndarray, np.ndarray, int]:
    """The x and the y of every pixel of the background, and its width."""
    width = W + EXTRA_WIDTH
    y, x = np.mgrid[0:H, 0:width].astype(np.float32)
    return x, y, width


def _mix(first: np.ndarray, second: np.ndarray, amount: np.ndarray) -> np.ndarray:
    """For every pixel: the first colour where amount is 0, the second where it is 1."""
    amount = np.clip(amount, 0, 1)[..., None]
    return first + (second - first) * amount


def _between(start: float, end: float, progress: float) -> float:
    return start + (end - start) * progress
