"""Everything written on a reel: the title, the price, the button, and captions that follow the voice."""
from PIL import Image, ImageDraw, ImageFont

from app.core.config import ROOT
from app.media.stage import FPS, H, Stage, W

TEXT_TOP = {"hook": 0.09, "hero": 0.09, "cta": 0.385}
# Instagram and TikTok put their own text and buttons in the lowest fifth, and down the right edge. The cta leaves room for its button.
CAPTION_END = {"hook": 0.77, "hero": 0.77, "cta": 0.72}
FONT = ROOT / "assets" / "fonts" / "Archivo.ttf"
BUTTON = "Shop now"
STEP = 62  # height of one caption line; three lines still fit under the hero
VOICE_AT = 0.25  # seconds into the shot


def load_font(size: float, width: int, weight: int) -> ImageFont.FreeTypeFont:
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
        font = load_font(size, 78, 800)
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
        tag = load_font(next(s for s in range(140, 60, -4) if load_font(s, 78, 800).getlength(price) <= W * 0.8), 78, 800)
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
        draw.text((W / 2, top + 52), BUTTON, font=load_font(54, 100, 700), fill=stage.ink, anchor="mm")
    return layer


def _caption_box(words: list[str], role: str) -> tuple[list[list[str]], float, float]:
    """The caption's lines, their width, and the top of its box."""
    font = load_font(52, 100, 600)
    lines, width = _wrap(words, font, 690), 690
    while len(narrower := _wrap(words, font, width - 20)) == len(lines) and all(font.getlength(" ".join(l)) <= 690 for l in narrower):
        lines, width = narrower, width - 20  # lines of about the same length
    return lines, max(font.getlength(" ".join(l)) for l in lines), H * CAPTION_END[role] - STEP * len(lines) - 40


def _caption(layer: Image.Image, lines: list[list[str]], width: float, top: float, spoken: int) -> None:
    font = load_font(52, 100, 600)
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


def overlays(shot: dict, price: str | None, label: str | None) -> list[tuple[Image.Image, float]]:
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
            ImageDraw.Draw(layer).text((W / 2, H * 0.965), label, font=load_font(34, 100, 600), fill=(255, 255, 255), anchor="mm", stroke_width=3, stroke_fill=(0, 0, 0))
        states.append((layer, until - at))
    return states
