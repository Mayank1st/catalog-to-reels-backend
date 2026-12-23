"""The coloured set and the product on it. The product's own pixels are only moved and scaled, never repainted."""
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

W, H, FPS = 1080, 1920, 30
# How each shot frames the product: left, top, right, bottom of its space, as parts of the frame. components/studio/reel-frame.tsx in the frontend repo uses the
# same numbers. A close-up fills the width and may run off the bottom; the others fit inside.
SPACE = {"hook": (-0.25, 0.31, 1.25, 0.74), "hero": (0.06, 0.305, 0.94, 0.65), "cta": (0.12, 0.07, 0.88, 0.36)}
# So that five reels in a row do not look like one template, by rank: turn of the set's colour, centred text, shape behind the cta's product
LOOKS = [(0, False, "disc"), (-150, True, "arch"), (-60, False, "band")]


def _oklab(rgb: np.ndarray) -> np.ndarray:
    v = rgb / 255
    v = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    lms = np.cbrt(v @ np.array([[0.4122, 0.2119, 0.0883], [0.5363, 0.6807, 0.2817], [0.0515, 0.1074, 0.63]]))
    return lms @ np.array([[0.2105, 1.978, 0.0259], [0.7936, -2.4286, 0.7828], [-0.0041, 0.4506, -0.8087]])


def _oklch(l: float, c: float, h: float) -> tuple[int, int, int]:
    a, b = c * math.cos(math.radians(h)), c * math.sin(math.radians(h))
    L, M, S = (l + 0.3963 * a + 0.2158 * b) ** 3, (l - 0.1056 * a - 0.0639 * b) ** 3, (l - 0.0895 * a - 1.2915 * b) ** 3
    lin = (4.0767 * L - 3.3077 * M + 0.2310 * S, -1.2684 * L + 2.6098 * M - 0.3413 * S, -0.0042 * L - 0.7034 * M + 1.7076 * S)
    out = []
    for v in lin:
        v = min(1.0, max(0.0, v))
        out.append(round(255 * (12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)))
    return tuple(out)


class Stage:
    """One product on the set of one shot. Same maths as lib/use-tone.ts and ReelFrame in the frontend repo, so the preview matches the reel."""

    def __init__(self, picture: Path, role: str, rank: int = 1):
        self.role = role
        turn, self.centred, self.shape = LOOKS[(rank - 1) % len(LOOKS)]
        image = Image.open(picture).convert("RGBA")
        self.hue, self.chroma, self.light = self._tone(image)
        self.hue = (self.hue + turn) % 360
        self.ink = (255, 255, 255) if self.light else self.colour(0.2, 0.5)
        self.price_ink = self.colour(0.25) if self.light else self.colour(0.92)
        self.background = self._set()
        self._place(image)

    def colour(self, l: float, k: float = 1) -> tuple[int, int, int]:
        return _oklch(l, self.chroma * k, self.hue)

    @staticmethod
    def _tone(image: Image.Image) -> tuple[float, float, bool]:
        px = np.asarray(image.resize((48, 48)), dtype=float).reshape(-1, 4)
        px = px[(px[:, 3] >= 200) & ~(px[:, :3] > 238).all(axis=1)][:, :3]
        if not len(px):
            return 330, 0.1, True
        lab = _oklab(px)
        chroma = np.hypot(lab[:, 1], lab[:, 2])
        weight = chroma.sum() or 1
        a, b = (lab[:, 1] * chroma).sum() / weight, (lab[:, 2] * chroma).sum() / weight
        return (math.degrees(math.atan2(b, a)) % 360, min(0.17, max(0.1, math.hypot(a, b) * 1.6)),
                bool(lab[:, 0].mean() > 0.68))

    def _set(self) -> Image.Image:
        """One colour, three sets: a lit wall for the hook, a studio floor for the hero, a shape behind the product for the cta."""
        w = W + 80  # spare width, so the light can drift sideways
        y, x = np.mgrid[0:H, 0:w].astype(np.float32)
        rgb = lambda l, k=1: np.array(self.colour(l, k), dtype=np.float32)
        mix = lambda a, b, t: a + (b - a) * np.clip(t, 0, 1)[..., None]
        if self.role == "hook":
            top, end, spot = (0.4, 0.3, 0.58) if self.light else (0.86, 0.72, 0.95)
            img = mix(rgb(top), rgb(end), y / H)
            img = mix(img, rgb(spot, 0.9), 1 - np.hypot((x - w * 0.2) / (w * 0.9), (y - H * 0.3) / (H * 0.45)))
        elif self.role == "hero":
            top, spot, floor = (0.47, 0.7, 0.36) if self.light else (0.77, 0.93, 0.66)
            img = mix(rgb(top), rgb(top + 0.06), y / (H * 0.6))
            img = mix(img, rgb(spot, 0.9), 1 - np.hypot((x - w / 2) / (w * 0.68), (y - H * 0.5) / (H * 0.4)))
            t = (y / H - 0.6) / 0.4
            img = np.where(t[..., None] < 0.26, mix(img, rgb(floor + 0.06), t / 0.26),
                           mix(rgb(floor + 0.06), rgb(floor - 0.1, 0.7), (t - 0.26) / 0.74))
        else:
            wall, disc = (0.34, 0.58) if self.light else (0.93, 0.78)
            _, top, _, end = SPACE["cta"]
            across, down, r = np.abs(x - w / 2), y - H * (top + end) / 2, W * 0.37
            inside = {"disc": r - np.hypot(across, down),
                      "arch": np.minimum(r - np.hypot(across, np.minimum(down, 0)), H * 0.37 - y),
                      "band": W * 0.24 - np.abs(down)}[self.shape]
            img = mix(rgb(wall, 0.6), rgb(disc), inside)
        img += np.random.default_rng(1).uniform(-1.2, 1.2, img.shape)  # hides banding
        return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))

    def _place(self, image: Image.Image) -> None:
        """Size the product for its space and give it a shadow. It may be larger than the frame."""
        left, top, right, bottom = (v * s for v, s in zip(SPACE[self.role], (W, H, W, H)))
        self.space = right - left, bottom - top
        self.centre = (left + right) / 2, (top + bottom) / 2
        k = self.space[0] / image.width
        if self.role != "hook":
            k = min(k, self.space[1] / image.height)
        image = image.resize((round(image.width * k), round(image.height * k)), Image.Resampling.LANCZOS)
        pad = 140  # room for the shadow
        self.product = Image.new("RGBA", (image.width + 2 * pad, image.height + 2 * pad))
        shadow = Image.new("L", self.product.size)
        shadow.paste(image.getchannel("A").point(lambda a: a * 0.38), (pad, pad + 54))
        self.product.putalpha(shadow.filter(ImageFilter.GaussianBlur(43)))
        self.product.alpha_composite(image, (pad, pad))
        self.at = self.centre[0] - image.width / 2 - pad, max(top, self.centre[1] - image.height / 2) - pad

    def frame(self, move: str = "still", t: float = 0) -> Image.Image:
        """The set and product at time t (0-1) of a move."""
        e = t * t * (3 - 2 * t)
        lerp = lambda a, b: a + (b - a) * e
        bw, bh = self.space
        scale, dx, dy, turn = {
            "still": (1, 0, 0, 0),
            "zoom_in": (lerp(0.94, 1.1), 0, 0, 0),
            "zoom_out": (lerp(1.1, 0.95), 0, 0, 0),
            "pan": (1.03, lerp(0.03, -0.03) * bw, 0, 0),
            "parallax": (lerp(0.98, 1.05), lerp(0.025, -0.025) * bw, lerp(0.015, -0.015) * bh, lerp(-2.5, 2.5)),
        }[move]
        left = round(40 + (0 if move == "still" else lerp(-30, 30)))
        out = self.background.crop((left, 0, left + W, H))
        (cx, cy), (px, py) = self.centre, self.at
        cos, sin = math.cos(math.radians(turn)) / scale, math.sin(math.radians(turn)) / scale
        ox, oy = cx + dx, cy + dy
        moved = self.product.transform((W, H), Image.Transform.AFFINE,
                                       (cos, sin, cx - px - cos * ox - sin * oy, -sin, cos, cy - py + sin * ox - cos * oy),
                                       Image.Resampling.BICUBIC)
        out.paste(moved, (0, 0), moved)
        return out
