"""Everything written on a reel: the title, the price, the button, and captions that follow the voice."""
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

from app.core.config import ROOT
from app.media.stage import FPS, H, Stage, W

FONT_FILE = ROOT / "assets" / "fonts" / "Archivo.ttf"
BUTTON_TEXT = "Shop now"
VOICE_AT = 0.25  # the voice starts so many seconds into the shot

# As parts of the height. Instagram and TikTok put their own text in the lowest fifth, so our
# captions end above it. The cta ends higher, because its button is below the caption.
TITLE_TOP = {"hook": 0.09, "hero": 0.09, "cta": 0.385}
CAPTION_BOTTOM = {"hook": 0.77, "hero": 0.77, "cta": 0.72}

LEFT_MARGIN = 65
GAP = 36  # between the title, the price and the caption
MAX_TITLE_WIDTH = W * 0.88
TITLE_LINE = 0.93  # height of a title line, as a part of the letter size
CAPTION_LINE = 62  # height of a caption line
MAX_CAPTION_WIDTH = 690

SLIDE_FRAMES = 6  # the title slides in during the first 6 frames
SLIDE_DISTANCE = 24  # pixels; less than GAP, so it never touches the caption

WHITE = (255, 255, 255)
GREY = (158, 158, 158)
BLACK = (0, 0, 0)
SEE_THROUGH_BLACK = (0, 0, 0, 204)


@dataclass
class Caption:
    """The words of the caption, split into lines, and where its box goes."""

    lines: list[list[str]]
    width: float
    top: float

    @property
    def height(self) -> float:
        return CAPTION_LINE * len(self.lines) + 40


@dataclass
class PriceTag:
    text: str
    font: ImageFont.FreeTypeFont
    width: float
    height: float


@dataclass
class Overlay:
    """A clear picture with text, and how long it is shown over the clip."""

    image: Image.Image
    seconds: float


def make_overlays(
    stage: Stage,
    role: str,
    title: str,
    words: list[dict],
    shot_seconds: float,
    price: str | None,
    label: str | None,
) -> list[Overlay]:
    """All text of one shot. A new picture starts whenever something changes: the title slides a
    step, or the voice says the next word."""
    caption = layout_caption([word["word"] for word in words], role)
    title_layer = draw_title_layer(stage, role, title, price, caption.top)
    changes = _get_changes(words)

    overlays = []
    for index, (start, slide_step, spoken_words) in enumerate(changes):
        end = shot_seconds
        if index + 1 < len(changes):
            end = changes[index + 1][0]
        seconds = end - start
        if seconds < 0.001:  # two changes at the same moment: only the last one counts
            continue

        image = Image.new("RGBA", (W, H))
        image.paste(title_layer, (0, _get_slide_offset(slide_step)))
        _draw_caption(image, caption, spoken_words)
        if label:
            _draw_label(image, label)
        overlays.append(Overlay(image, seconds))
    return overlays


def _get_changes(words: list[dict]) -> list[tuple[float, int, int]]:
    """Every moment something changes: (second, step of the slide, number of spoken words)."""
    moments = []
    for step in range(SLIDE_FRAMES):
        moments.append((step / FPS, "slide", step))
    for number, word in enumerate(words, start=1):
        moments.append((VOICE_AT + word["start"], "word", number))
    moments.sort()

    changes = []
    slide_step = 0
    spoken_words = 0
    for second, kind, value in moments:
        if kind == "slide":
            slide_step = value
        else:
            spoken_words = value
        changes.append((second, slide_step, spoken_words))
    return changes


def _get_slide_offset(step: int) -> int:
    """Fast at first, then slower, until the title is in its place."""
    remaining = 1 - step / (SLIDE_FRAMES - 1)
    return round(remaining**2 * SLIDE_DISTANCE)


# ---------- Fonts and lines ----------

def load_font(size: float, width: int, weight: int) -> ImageFont.FreeTypeFont:
    """Archivo is one file with every width and weight in it."""
    font = ImageFont.truetype(str(FONT_FILE), round(size))
    settings_by_name = {"Width": width, "Weight": weight}
    values = []
    for axis in font.get_variation_axes():
        name = axis["name"]
        if isinstance(name, bytes):
            name = name.decode()
        values.append(settings_by_name[name])
    font.set_variation_by_axes(values)
    return font


def _load_title_font(size: float) -> ImageFont.FreeTypeFont:
    return load_font(size, width=78, weight=800)


def _load_caption_font() -> ImageFont.FreeTypeFont:
    return load_font(52, width=100, weight=600)


def _split_into_lines(words: list[str], font, max_width: float) -> list[list[str]]:
    """Put words on a line until the next one does not fit."""
    lines = [[]]
    for word in words:
        current_line = lines[-1]
        longer_line = " ".join([*current_line, word])
        if current_line and font.getlength(longer_line) > max_width:
            lines.append([word])
        else:
            current_line.append(word)
    return lines


def _get_widest(lines: list[list[str]], font) -> float:
    return max(font.getlength(" ".join(line)) for line in lines)


# ---------- Title, price and button ----------

def draw_title_layer(
    stage: Stage, role: str, title: str, price: str | None, caption_top: float
) -> Image.Image:
    """The title. On the cta also the price and the button."""
    layer = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(layer)
    top = TITLE_TOP[role] * H

    if price is None:
        _draw_title(draw, stage, title, top, room=380)
        return layer

    # The title gets the room that the price and the caption leave
    tag = _layout_price_tag(price)
    room = caption_top - top - tag.height - 2 * GAP
    title_bottom = _draw_title(draw, stage, title, top, room)
    _draw_price_tag(draw, stage, tag, title_bottom + GAP)
    _draw_button(draw, stage)
    return layer


def _layout_title(title: str, room: float) -> tuple[ImageFont.FreeTypeFont, list[str], int]:
    """The largest letters with which the title still fits its width and height."""
    words = title.split()
    for size in range(240, 30, -6):
        font = _load_title_font(size)
        lines = _split_into_lines(words, font, MAX_TITLE_WIDTH)
        fits_width = _get_widest(lines, font) <= MAX_TITLE_WIDTH
        fits_height = len(lines) * size * TITLE_LINE <= room
        if fits_width and fits_height:
            break
    return font, [" ".join(line) for line in lines], size


def _draw_title(draw, stage: Stage, title: str, top: float, room: float) -> float:
    """Returns where the title ends."""
    font, lines, size = _layout_title(title, room)
    # Pillow's anchor says which point of the text x and y mean: m = middle, l = left, s = baseline
    if stage.centred:
        x, anchor = W / 2, "ms"
    else:
        x, anchor = LEFT_MARGIN, "ls"

    y = top
    for line in lines:
        draw.text((x, y + size * 0.8), line, font=font, fill=stage.ink, anchor=anchor)
        y += size * TITLE_LINE
    return y


def _layout_price_tag(price: str) -> PriceTag:
    """The largest letters with which the price still fits."""
    for size in range(140, 60, -4):
        font = _load_title_font(size)
        if font.getlength(price) <= W * 0.8:
            break
    return PriceTag(
        text=price, font=font, width=font.getlength(price) + 96, height=font.size * 1.36
    )


def _draw_price_tag(draw, stage: Stage, tag: PriceTag, top: float) -> None:
    left = LEFT_MARGIN
    if stage.centred:
        left = (W - tag.width) / 2
    box = (left, top, left + tag.width, top + tag.height)
    draw.rounded_rectangle(box, 30, fill=stage.ink)
    middle = top + tag.height / 2
    draw.text((left + 48, middle), tag.text, font=tag.font, fill=stage.price_ink, anchor="lm")


def _draw_button(draw, stage: Stage) -> None:
    width, height = 380, 104
    left = (W - width) / 2
    top = CAPTION_BOTTOM["cta"] * H + 24
    box = (left, top, left + width, top + height)
    draw.rounded_rectangle(box, height / 2, outline=stage.ink, width=6)
    font = load_font(54, width=100, weight=700)
    centre = (W / 2, top + height / 2)
    draw.text(centre, BUTTON_TEXT, font=font, fill=stage.ink, anchor="mm")


# ---------- Caption ----------

def layout_caption(words: list[str], role: str) -> Caption:
    font = _load_caption_font()
    max_width = MAX_CAPTION_WIDTH
    lines = _split_into_lines(words, font, max_width)

    # Make the box narrower while the number of lines stays the same. That gives lines of about
    # the same length, instead of one long line and one lonely word
    while True:
        max_width -= 20
        narrower_lines = _split_into_lines(words, font, max_width)
        needs_more_lines = len(narrower_lines) != len(lines)
        if needs_more_lines or _get_widest(narrower_lines, font) > MAX_CAPTION_WIDTH:
            break
        lines = narrower_lines

    caption = Caption(lines=lines, width=_get_widest(lines, font), top=0)
    caption.top = H * CAPTION_BOTTOM[role] - caption.height
    return caption


def _draw_caption(image: Image.Image, caption: Caption, spoken_words: int) -> None:
    """Words that were already spoken are white, the others grey."""
    font = _load_caption_font()
    # Drawn on its own layer first, so the box is see-through over the clip
    layer = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(layer)
    left = (W - caption.width) / 2 - 39
    right = (W + caption.width) / 2 + 39
    box = (left, caption.top, right, caption.top + caption.height)
    draw.rounded_rectangle(box, 26, fill=SEE_THROUGH_BLACK)

    word_number = 0
    for row, line in enumerate(caption.lines):
        x = (W - font.getlength(" ".join(line))) / 2
        y = caption.top + 20 + CAPTION_LINE * (row + 0.5)
        for word in line:
            word_number += 1
            colour = GREY
            if word_number <= spoken_words:
                colour = WHITE
            draw.text((x, y), word, font=font, fill=colour, anchor="lm")
            x += font.getlength(word + " ")
    image.alpha_composite(layer)


def _draw_label(image: Image.Image, label: str) -> None:
    """The warning at the bottom of a reel from fake mode."""
    draw = ImageDraw.Draw(image)
    draw.text(
        (W / 2, H * 0.965),
        label,
        font=load_font(34, width=100, weight=600),
        fill=WHITE,
        anchor="mm",
        stroke_width=3,
        stroke_fill=BLACK,
    )
