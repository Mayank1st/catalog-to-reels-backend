"""Pictures and video: the coloured set, cheap motion, captions and the final reel.

The product's own pixels are only moved and scaled, never repainted.
"""
import json
import math
import subprocess
import tempfile
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config

W, H, FPS = 1080, 1920, 30
# How each shot frames the product: left, top, right, bottom of its space, as parts of the frame. components/studio/reel-frame.tsx in the frontend repo uses the
# same numbers. A close-up fills the width and may run off the bottom; the others fit inside.
SPACE = {"hook": (-0.25, 0.31, 1.25, 0.74), "hero": (0.06, 0.305, 0.94, 0.65), "cta": (0.12, 0.07, 0.88, 0.36)}
TEXT_TOP = {"hook": 0.09, "hero": 0.09, "cta": 0.385}
# Instagram and TikTok put their own text and buttons in the lowest fifth, and down the right edge. The cta leaves room for its button.
CAPTION_END = {"hook": 0.77, "hero": 0.77, "cta": 0.72}
# So that five reels in a row do not look like one template, by rank: turn of the set's colour, centred text, shape behind the cta's product
LOOKS = [(0, False, "disc"), (-150, True, "arch"), (-60, False, "band")]
FONT = config.ROOT / "assets" / "fonts" / "Archivo.ttf"
BUTTON = "Shop now"
STEP = 62  # height of one caption line; three lines still fit under the hero
_slots = threading.Semaphore(4)  # renders at the same time


def ffmpeg(*args, stdin=None) -> None:
    done = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], input=stdin,
                          capture_output=True, timeout=300)
    if done.returncode:
        raise RuntimeError(f"ffmpeg: {done.stderr.decode(errors='replace')[-300:]}")


def probe(path: Path) -> float:
    """Length in seconds. Raises if the file is not a readable video."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "format=duration:stream=width", "-of", "json", str(path)], capture_output=True, timeout=60)
    info = json.loads(out.stdout or b"{}")
    if out.returncode or not info.get("streams"):
        raise RuntimeError("not a readable video file")
    return float(info["format"]["duration"])


# ---------- The set ----------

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


def cheap_clip(stage: Stage, move: str, seconds: float, out: Path) -> None:
    """Camera motion made from the still. No model is involved."""
    n = round(seconds * FPS)
    tmp = out.with_suffix(".tmp.mp4")
    with _slots:
        p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                              "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                              "-crf", "17", "-pix_fmt", "yuv420p", str(tmp)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for i in range(n):
                p.stdin.write(stage.frame(move, i / (n - 1)).tobytes())
        except BrokenPipeError:
            pass  # ffmpeg stopped; its message is raised below
        _, err = p.communicate()
        if p.returncode:
            raise RuntimeError(f"ffmpeg: {err.decode(errors='replace')[-300:]}")
    tmp.replace(out)


def video_still(stage: Stage, out: Path) -> None:
    """The first frame we give the video model: the same composed picture, at the model's size."""
    stage.frame().crop((0, 24, W, H - 24)).resize((480, 832), Image.Resampling.LANCZOS).save(out, quality=95)


def critic_frames(clip: Path, folder: Path) -> list[Path]:
    """Five evenly spaced frames, from first to last."""
    folder.mkdir(parents=True, exist_ok=True)
    seconds = probe(clip)
    paths = [folder / f"{i + 1}.jpg" for i in range(5)]
    for i, path in enumerate(paths):
        ffmpeg("-ss", f"{(seconds - 0.15) * i / 4:.3f}", "-i", clip, "-frames:v", 1, "-vf", "scale=540:-2", "-q:v", 3, path)
    return paths


def contact_sheet(frames: list[Path]) -> Path:
    """The frames side by side with their numbers, 2000 pixels wide: the critic's model takes 3 images at most."""
    pictures = [Image.open(f).convert("RGB") for f in frames]
    w, h = 384, round(384 * pictures[0].height / pictures[0].width)
    sheet = Image.new("RGB", ((w + 20) * len(pictures) - 20, h + 50), "white")
    draw = ImageDraw.Draw(sheet)
    for i, picture in enumerate(pictures):
        sheet.paste(picture.resize((w, h)), (i * (w + 20), 50))
        draw.text((i * (w + 20) + w / 2, 25), f"Frame {i + 1}", "black", _font(32, 100, 700), anchor="mm")
    out = frames[0].with_name("sheet.jpg")
    sheet.save(out, quality=90)
    return out


# ---------- Text ----------

def _font(size: float, width: int, weight: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONT), round(size))
    values = {"Weight": weight, "Width": width}
    font.set_variation_by_axes([values[(a["name"].decode() if isinstance(a["name"], bytes) else a["name"])] for a in font.get_variation_axes()])
    return font


def _wrap(words: list[str], font, width: float) -> list[list[str]]:
    lines = [[]]
    for w in words:
        if lines[-1] and font.getlength(" ".join([*lines[-1], w])) > width:
            lines.append([])
        lines[-1].append(w)
    return lines


def _title(text: str, room: float) -> tuple[ImageFont.FreeTypeFont, list[str], float]:
    """The largest size where every word fits the width and the block stays above the product."""
    for size in range(240, 30, -6):
        font = _font(size, 78, 800)
        lines = _wrap(text.split(), font, W * 0.88)
        if all(font.getlength(" ".join(l)) <= W * 0.88 for l in lines) and len(lines) * size * 0.93 <= room:
            break
    return font, [" ".join(l) for l in lines], size


def _text_layer(stage: Stage, shot: dict, price: str | None, caption_top: float) -> Image.Image:
    """The title. On the cta also the price and the button; the title takes the room that they and the caption leave."""
    layer = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(layer)
    y, room, gap = TEXT_TOP[shot["role"]] * H, 380, 36
    if price:
        tag = _font(next(s for s in range(140, 60, -4) if _font(s, 78, 800).getlength(price) <= W * 0.8), 78, 800)
        wide, tall = tag.getlength(price) + 96, tag.size * 1.36
        room = caption_top - y - tall - 2 * gap
    font, lines, size = _title(shot["on_screen_text"], room)
    for line in lines:
        draw.text((W / 2 if stage.centred else 65, y + size * 0.8), line, font=font, fill=stage.ink, anchor="ms" if stage.centred else "ls")
        y += size * 0.93
    if price:
        y, left = y + gap, (W - wide) / 2 if stage.centred else 65
        draw.rounded_rectangle((left, y, left + wide, y + tall), 30, fill=stage.ink)
        draw.text((left + 48, y + tall / 2), price, font=tag, fill=stage.price_ink, anchor="lm")
        top = CAPTION_END["cta"] * H + 24
        draw.rounded_rectangle((W / 2 - 190, top, W / 2 + 190, top + 104), 52, outline=stage.ink, width=6)
        draw.text((W / 2, top + 52), BUTTON, font=_font(54, 100, 700), fill=stage.ink, anchor="mm")
    return layer


def _caption_box(words: list[str], role: str) -> tuple[list[list[str]], float, float]:
    """The caption's lines, their width, and the top of its box."""
    font = _font(52, 100, 600)
    lines, width = _wrap(words, font, 690), 690
    while len(narrower := _wrap(words, font, width - 20)) == len(lines) and all(font.getlength(" ".join(l)) <= 690 for l in narrower):
        lines, width = narrower, width - 20  # lines of about the same length
    return lines, max(font.getlength(" ".join(l)) for l in lines), H * CAPTION_END[role] - STEP * len(lines) - 40


def _caption(layer: Image.Image, lines: list[list[str]], width: float, top: float, spoken: int) -> None:
    font = _font(52, 100, 600)
    box = Image.new("RGBA", layer.size)
    draw = ImageDraw.Draw(box)
    draw.rounded_rectangle(((W - width) / 2 - 39, top, (W + width) / 2 + 39, top + STEP * len(lines) + 40), 26, fill=(0, 0, 0, 204))
    n = 0
    for row, line in enumerate(lines):
        x = (W - font.getlength(" ".join(line))) / 2
        for w in line:
            draw.text((x, top + 20 + STEP * (row + 0.5)), w, font=font, fill=(255, 255, 255) if n < spoken else (158, 158, 158), anchor="lm")
            x += font.getlength(w + " ")
            n += 1
    layer.alpha_composite(box)


def _overlays(shot: dict, price: str | None, label: str | None) -> list[tuple[Image.Image, float]]:
    """Pictures and how long each one shows: the text slides in, then one caption state per spoken word."""
    lines, width, top = _caption_box([w["word"] for w in shot["words"]], shot["role"])
    text = _text_layer(shot["stage"], shot, price, top)
    marks = [(i / FPS, "slide", i) for i in range(6)] + [(VOICE_AT + w["start"], "word", i + 1) for i, w in enumerate(shot["words"])]
    marks.sort()
    states, slide, spoken = [], 0, 0
    for i, (at, kind, value) in enumerate(marks):
        slide, spoken = (value, spoken) if kind == "slide" else (slide, value)
        until = marks[i + 1][0] if i + 1 < len(marks) else shot["seconds"]
        if until - at < 0.001:
            continue
        layer = Image.new("RGBA", (W, H))
        layer.paste(text, (0, round((1 - slide / 5) ** 2 * 24)))  # less than the gap to the caption
        _caption(layer, lines, width, top, spoken)
        if label:
            ImageDraw.Draw(layer).text((W / 2, H * 0.965), label, font=_font(34, 100, 600), fill=(255, 255, 255), anchor="mm", stroke_width=3, stroke_fill=(0, 0, 0))
        states.append((layer, until - at))
    return states


VOICE_AT = 0.25  # seconds into the shot


def assemble(shots: list[dict], price: str, music: Path, out: Path) -> None:
    """Three clips, text, captions, voice and music in one MP4. Each shot brings its `stage`. A `label` on a shot is burned in."""
    tmp = out.with_suffix(".tmp.mp4")
    with _slots, tempfile.TemporaryDirectory() as folder:
        listing = ["ffconcat version 1.0"]
        for shot in shots:
            for image, seconds in _overlays(shot, price if shot["role"] == "cta" else None, shot["label"]):
                path = Path(folder) / f"{len(listing)}.png"
                image.save(path, compress_level=1)
                listing += [f"file '{path.name}'", f"option framerate {FPS}", f"duration {seconds:.4f}"]  # without the option, ffmpeg cuts at 25 a second
        listing += [f"file '{path.name}'", f"option framerate {FPS}"]  # the last entry needs repeating for its duration to count
        track = Path(folder) / "track.ffconcat"
        track.write_text("\n".join(listing))

        inputs, chain, start = [], [], 0.0
        for i, shot in enumerate(shots):
            inputs += ["-i", shot["clip"]]
            stretch = shot["seconds"] / probe(shot["clip"])
            chain.append(f"[{i}:v]setpts=(PTS-STARTPTS)*{stretch:.5f},scale={W}:{H}:force_original_aspect_ratio=increase,"
                         f"crop={W}:{H},setsar=1,fps={FPS},tpad=stop_mode=clone:stop_duration=1,trim=duration={shot['seconds']:.4f},"
                         f"setpts=PTS-STARTPTS,format=yuv420p[v{i}]")
        for i, shot in enumerate(shots):
            inputs += ["-i", shot["voice"]]
            chain.append(f"[{i + 3}:a]aresample=48000,adelay={round((start + VOICE_AT) * 1000)}:all=1[a{i}]")
            start += shot["seconds"]
        inputs += ["-stream_loop", "-1", "-i", music, "-f", "concat", "-safe", "0", "-i", track]
        chain += [
            "[v0][v1][v2]concat=n=3:v=1:a=0[base]",
            f"[7:v]fps={FPS},format=rgba[text]", "[base][text]overlay=eof_action=repeat:format=auto,format=yuv420p[v]",
            f"[a0][a1][a2]amix=inputs=3:normalize=0,apad,atrim=duration={start:.4f},asplit[voice][key]",
            f"[6:a]aresample=48000,atrim=duration={start:.4f},volume=0.5,afade=t=out:st={start - 0.8:.3f}:d=0.8[bed]",
            "[bed][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=350[low]",
            "[voice][low]amix=inputs=2:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]"]
        ffmpeg(*inputs, "-filter_complex", ";".join(chain), "-map", "[v]", "-map", "[a]", "-t", f"{start:.4f}",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", tmp)
    tmp.replace(out)
