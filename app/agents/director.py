"""Writes the 3 shots of a reel, and rewrites one after a person's comment."""
import re
import textwrap
from pathlib import Path

from app.agents import base
from app.agents.base import Call
from app.agents.prompts import DIRECTOR, REWRITE
from app.agents.schemas import ReelPlan, ShotPlan
from app.core.money import money

ROLES = ["hook", "hero", "cta"]
PRICE = re.compile(r"(?:[$€£₹]|\b[A-Z]{3}\b) ?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?) (?:Canadian |US )?(?:dollars|bucks|CAD|USD)")


def tidy(s: ShotPlan, product: dict) -> ShotPlan:
    """Prices were checked; now write them all the same way. The last shot always shows the real product name, cut after a word if it is very long."""
    price = money(product["currency"], product["price"])
    s.on_screen_text = textwrap.shorten(product["title"], 48, placeholder="") if s.role == "cta" else PRICE.sub(price, s.on_screen_text)
    s.voice_over = PRICE.sub(price, s.voice_over)
    return s


def check_shot(s: ShotPlan, product: dict) -> None:
    base.need(len(s.on_screen_text.split()) <= 6 or s.role == "cta", f"{s.role}: more than 6 words on screen")
    base.need((1 if s.role == "cta" else 6) <= len(s.voice_over.split()) <= 12, f"{s.role}: not 6 to 12 spoken words")
    said = f"{s.on_screen_text} {s.voice_over}"
    prices = [a or b for a, b in PRICE.findall(said)]
    base.need(all(float(p.replace(",", "")) == float(product["price"]) for p in prices), f"{s.role}: wrong price")
    base.need(not re.search(r"\b(hundred|thousand|ty|teen)\b.*\bdollars\b", said, re.I), f"{s.role}: price is not in digits")


def direct(mode: str, call: Call, product: dict, photo: Path) -> list[ShotPlan]:
    def check(a: ReelPlan):
        base.need([s.role for s in a.shots] == ROLES, "shots are not hook, hero, cta")
        base.need(10 <= sum(s.seconds for s in a.shots) <= 15, "the reel is not 10 to 15 seconds")
        for s in a.shots:
            check_shot(s, product)

    return [tidy(s, product) for s in base.ask(mode, call, "director", DIRECTOR, product, [photo], ReelPlan, 700, check).shots]


def redirect(mode: str, call: Call, product: dict, photo: Path, shot: dict, comment: str) -> ShotPlan:
    def check(a: ShotPlan):
        base.need(a.role == shot["role"], "the role changed")
        check_shot(a, product)

    return tidy(base.ask(mode, call, "director_redo", REWRITE, {**product, "shot": shot, "comment": comment}, [photo], ShotPlan, 700, check), product)
