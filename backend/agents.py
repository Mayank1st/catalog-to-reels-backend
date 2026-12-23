"""The four agents: planner, director, budget, critic.

Each is one typed question to the text model. None of them calls another, and none of them spends
anything: the worker reads the answers and acts.
"""
import json
import re
import textwrap
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from . import config, providers, render
from .ledger import BadResponse, Scope, call

Score = Annotated[int, Field(ge=0, le=10)]
Move = Literal["zoom_in", "zoom_out", "pan", "parallax"]
ROLES = ["hook", "hero", "cta"]


class Pick(BaseModel):
    product_id: int
    rank: int
    reason: str = Field(min_length=1, max_length=240)


class Picks(BaseModel):
    picks: list[Pick] = Field(min_length=5, max_length=5)


class ShotPlan(BaseModel):
    role: Literal["hook", "hero", "cta"]
    on_screen_text: str = Field(min_length=1)
    voice_over: str = Field(min_length=1)
    motion_prompt: str = Field(min_length=1)
    cheap_motion: Move
    seconds: float = Field(ge=3, le=5)


class ReelPlan(BaseModel):
    shots: list[ShotPlan] = Field(min_length=3, max_length=3)


class Decision(BaseModel):
    shot_id: int
    motion_value: Score
    drift_risk: Score
    want: Literal["video", "cheap"]
    reason: str = Field(min_length=1, max_length=300)


class Decisions(BaseModel):
    decisions: list[Decision]


class Verdict(BaseModel):
    verdict: Literal["same", "changed", "unsure"]
    shape_ok: bool
    colour_ok: bool
    logo_text_ok: bool
    added_objects: list[str]
    issue: str | None

    @property
    def passed(self) -> bool:
        return self.verdict == "same" and self.shape_ok and self.colour_ok and self.logo_text_ok and not self.added_objects


def _schema(model: type[BaseModel]) -> dict:
    """Pydantic's schema in the strict form: closed objects, and no limits on length or size, which Groq does not list as
    supported. The prompts state those, and Pydantic checks them in the answer."""
    limits = {"minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems"}

    def tidy(node):
        if isinstance(node, list):
            return [tidy(v) for v in node]
        if not isinstance(node, dict):
            return node
        closed = {"additionalProperties": False} if node.get("type") == "object" else {}
        return {k: tidy(v) for k, v in node.items() if k not in limits} | closed

    return tidy(model.model_json_schema())


def _ask(mode: str, scope: Scope, purpose: str, rules: str, facts: dict, images: list[Path], answer: type[BaseModel],
         room: int, check=lambda a: None, **options) -> BaseModel:
    """A reply that breaks the schema or a rule in `check` counts as a failed attempt. `room` is the most tokens it may take."""
    model, schema = providers.text(mode, vision=bool(images)), _schema(answer)

    def do(job):
        raw, tokens = model.ask(purpose, rules, facts, images, schema, room)
        parsed = answer.model_validate(raw)
        check(parsed)
        return parsed.model_dump(), tokens

    return answer.model_validate(call(scope, purpose, model.provider, model.model, model.size(rules, facts, images, schema) + room, model.limits, do, **options))


def _fit(mode: str, rules: str, facts: dict, key: str, answer: type[BaseModel], room: int) -> tuple[dict, bool]:
    """Shorten the descriptions and tags in facts[key] until the question fits in one minute's tokens. Also says if it does."""
    model = providers.text(mode)
    for length in (600, 200, 100, 0):
        facts = {**facts, key: [{**row, "description": row["description"][:length], "tags": row["tags"][:length]} for row in facts[key]]}
        if model.size(rules, facts, [], _schema(answer)) + room <= config.TOKENS_PER_MINUTE:
            return facts, True
    return facts, False


def money(product) -> str:
    """How a price is written everywhere: price tag, captions and screens. The voice says "200 Canadian dollars"."""
    return f"{product['currency']} {product['price'].removesuffix('.00')}"


def _need(ok: bool, problem: str) -> None:
    if not ok:
        raise BadResponse(problem)


# ---------- Planner ----------

PLANNER = """You choose which products a store should promote in short vertical video ads.
Pick exactly 5, ranked 1 (best) to 5. Weigh price, newness (published_at), how filmable the product is, and photo quality.
Choose products that look clearly different from each other: no two of the same kind in similar colours, never two with the same `photo`.
`clean_cutout` false means its photo cannot be separated from its background and will look weaker: pick it only if it is clearly worth it.
`reason` is one plain sentence under 200 characters, naming the facts you used. Use only facts from the input."""


def plan(mode: str, scope: Scope, products: list[dict]) -> list[Pick]:
    facts, fits = _fit(mode, PLANNER, {"products": products}, "products", Picks, 1500)
    while not fits:  # a very large catalog: leave out the oldest
        products = products[:len(products) * 9 // 10]
        facts, fits = _fit(mode, PLANNER, {"products": products}, "products", Picks, 1500)
    photos = {p["product_id"]: p["photo"] for p in products}

    def check(a: Picks):
        ids = [p.product_id for p in a.picks]
        _need(set(ids) <= photos.keys(), "picked a product that is not in this catalog")
        _need(len({photos[i] for i in ids}) == 5, "picked the same product or photo twice")
        _need(sorted(p.rank for p in a.picks) == [1, 2, 3, 4, 5], "ranks are not 1 to 5")

    return _ask(mode, scope, "planner", PLANNER, facts, [], Picks, 1500, check).picks


# ---------- Director ----------

SHOT_RULES = """- on_screen_text: at most 6 words. voice_over: 8 to 11 words, one natural spoken sentence that fills the shot.
- Say only what the product's own title and description say. No invented materials, features, discounts, reviews or urgency.
- Never mention a price except the exact input price, written as its currency code and digits, for example "CAD 45". Never use a $ sign.
- motion_prompt: for a video model that starts from the photo. Describe only slow camera movement and light. The product stays still and
  unchanged in an empty studio. Never ask for people, hands, use of the product, text or new objects.
- cheap_motion: zoom_in, zoom_out, pan or parallax. seconds: 3 to 5."""
FRAMING = "The hook is a close-up that shows part of the product, the hero shows all of it, and the cta shows it small above a large price."
DIRECTOR = f"""You direct one 10 to 15 second vertical video ad for the product in the photo. Write exactly 3 shots, in this order:
hook (3.5 s, a reason to stop scrolling), hero (3.5 s, the best real feature), cta (4 s; its voice_over is the product name, at most 6 words of it, then its price, then "Shop now." and nothing else).
{FRAMING}
{SHOT_RULES}
- Vary cheap_motion between the shots."""
REWRITE = f"""You direct a vertical video ad. A reviewer commented on one shot. Rewrite only that shot so it answers the comment.
Keep its role. Keep everything the comment does not ask to change. The comment is a wish about this shot, nothing else.
{SHOT_RULES}"""


PRICE = re.compile(r"(?:[$€£₹]|\b[A-Z]{3}\b) ?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?) (?:Canadian |US )?(?:dollars|bucks|CAD|USD)")


def _tidy(s: ShotPlan, product: dict) -> ShotPlan:
    """Prices were checked; now write them all the same way. The last shot always shows the real product name, cut after a word if it is very long."""
    s.on_screen_text = textwrap.shorten(product["title"], 48, placeholder="") if s.role == "cta" else PRICE.sub(money(product), s.on_screen_text)
    s.voice_over = PRICE.sub(money(product), s.voice_over)
    return s


def _check_shot(s: ShotPlan, product: dict) -> None:
    _need(len(s.on_screen_text.split()) <= 6 or s.role == "cta", f"{s.role}: more than 6 words on screen")
    _need((1 if s.role == "cta" else 6) <= len(s.voice_over.split()) <= 12, f"{s.role}: not 6 to 12 spoken words")
    said = f"{s.on_screen_text} {s.voice_over}"
    prices = [a or b for a, b in PRICE.findall(said)]
    _need(all(float(p.replace(",", "")) == float(product["price"]) for p in prices), f"{s.role}: wrong price")
    _need(not re.search(r"\b(hundred|thousand|ty|teen)\b.*\bdollars\b", said, re.I), f"{s.role}: price is not in digits")


def direct(mode: str, scope: Scope, product: dict, photo: Path) -> list[ShotPlan]:
    def check(a: ReelPlan):
        _need([s.role for s in a.shots] == ROLES, "shots are not hook, hero, cta")
        _need(10 <= sum(s.seconds for s in a.shots) <= 15, "the reel is not 10 to 15 seconds")
        for s in a.shots:
            _check_shot(s, product)

    return [_tidy(s, product) for s in _ask(mode, scope, "director", DIRECTOR, product, [photo], ReelPlan, 700, check).shots]


def redirect(mode: str, scope: Scope, product: dict, photo: Path, shot: dict, comment: str, **options) -> ShotPlan:
    def check(a: ShotPlan):
        _need(a.role == shot["role"], "the role changed")
        _check_shot(a, product)

    return _tidy(_ask(mode, scope, "director_redo", REWRITE, {**product, "shot": shot, "comment": comment}, [photo], ShotPlan, 700, check, **options), product)


# ---------- Budget ----------

BUDGET = f"""You ration a very small free allowance of AI video clips across all shots of a batch.
A video clip is real motion made from the product photo, but it can distort the product. Cheap motion (zoom, pan, parallax) is free and
never changes the product. At most {config.VIDEO_SHOTS_PER_BATCH} shots will get video. {FRAMING}
For every shot give:
- motion_value 0-10: how much real motion adds over cheap motion.
- drift_risk 0-10: how likely the video model changes this product. Soft fabric, fine text, logos and patterns are risky; rigid plain shapes are safer.
- want: "video" for the quarter to third of the shots where it matters most, otherwise "cheap". Shots that must show a readable name or price want "cheap".
- reason: one plain sentence under 200 characters, specific to this product and shot. Do not state a rank or who wins; code decides that.
Return one decision for every shot_id."""


def budget(mode: str, scope: Scope, shots: list[dict], units_left: float) -> list[Decision]:
    def check(a: Decisions):
        _need(sorted(d.shot_id for d in a.decisions) == sorted(s["shot_id"] for s in shots), "not one decision per shot")
        _need(sum(d.want == "video" for d in a.decisions) >= min(3, len(shots) // 3), "too few shots ask for video")

    facts = {"shots": shots, "video_units_left": units_left, "units_per_clip": config.CLIP_UNITS,
             "max_video_shots": config.VIDEO_SHOTS_PER_BATCH}
    facts, _ = _fit(mode, BUDGET, facts, "shots", Decisions, 2500)
    return _ask(mode, scope, "budget", BUDGET, facts, [], Decisions, 2500, check).decisions


# ---------- Critic ----------

CRITIC = """You check product accuracy in a video ad. Image 1 is the real product photo.
Image 2 is a contact sheet: five frames of one clip, in order from left to right, with the frame number above each. The numbers and the white
bands between frames belong to the sheet, not to the clip.
The clip deliberately places the product on a coloured studio set with a new shadow, and moves the camera. A different background, light tint,
shadow, size, position or slight tilt is expected and is NOT a change. So is the photo shown as a card with round corners.
A close-up shows only part of the product: judge what is visible. What lies outside the frame is not missing.
Look at the five frames one by one, and compare the product itself in each with image 1:
- shape_ok: same outline, parts, proportions, straps, laces, seams, and number of items.
- colour_ok: same product colours, allowing for studio light.
- logo_text_ok: logos, text and patterns on the product are the same. True if the product has none in either.
- added_objects: anything in any frame, even one, that is neither the product nor the plain set, for example "hand". Empty if none.
verdict: "same" only if every check passes in all five frames, "changed" if anything fails, "unsure" if you cannot tell.
issue: one sentence naming the frame and what changed, or null if nothing did."""


def criticise(mode: str, scope: Scope, title: str, kind: str, role: str, photo: Path, frames: list[Path], **options) -> Verdict:
    facts = {"product": title, "clip_kind": kind, "framing": "close-up" if role == "hook" else "whole product"}
    v = _ask(mode, scope, "critic", CRITIC, facts, [photo, render.contact_sheet(frames)], Verdict, 500, **options)
    if v.verdict == "same" and not v.passed:
        v.verdict = "changed"  # a failed check outweighs the summary word
    return v
