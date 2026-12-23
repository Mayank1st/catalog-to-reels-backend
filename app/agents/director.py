"""Writes the 3 shots of a reel, and rewrites one after a person's comment."""
import re
import textwrap
from pathlib import Path

from app.agents.base import Call, Question, ask, require
from app.agents.prompts import DIRECTOR, REWRITE
from app.agents.schemas import ReelPlan, ShotPlan
from app.core.money import money

ROLES = ["hook", "hero", "cta"]
MAX_ANSWER_TOKENS = 700
LONGEST_TITLE = 48  # letters that fit on the last shot

# A price in any form the model may use: "$180", "CAD 180.00" or "180 dollars"
NUMBER = r"(\d[\d,]*(?:\.\d+)?)"
PRICE = re.compile(
    r"(?:[$€£₹]|\b[A-Z]{3}\b) ?" + NUMBER
    + "|"
    + NUMBER + r" (?:Canadian |US )?(?:dollars|bucks|CAD|USD)"
)
PRICE_IN_WORDS = re.compile(r"\b(hundred|thousand|ty|teen)\b.*\bdollars\b", re.IGNORECASE)


def write_reel(mode: str, call: Call, product: dict, photo: Path) -> list[ShotPlan]:
    question = Question(
        purpose="director",
        rules=DIRECTOR,
        facts=product,
        images=[photo],
        answer_type=ReelPlan,
        max_answer_tokens=MAX_ANSWER_TOKENS,
    )

    def check_answer(plan: ReelPlan) -> None:
        roles = [shot.role for shot in plan.shots]
        require(roles == ROLES, "shots are not hook, hero, cta")
        total_seconds = sum(shot.seconds for shot in plan.shots)
        require(10 <= total_seconds <= 15, "the reel is not 10 to 15 seconds")
        for shot in plan.shots:
            check_shot(shot, product)

    plan = ask(mode, call, question, check_answer)
    return [tidy_shot(shot, product) for shot in plan.shots]


def rewrite_shot(
    mode: str, call: Call, product: dict, photo: Path, shot: dict, comment: str
) -> ShotPlan:
    question = Question(
        purpose="director_redo",
        rules=REWRITE,
        facts={**product, "shot": shot, "comment": comment},
        images=[photo],
        answer_type=ShotPlan,
        max_answer_tokens=MAX_ANSWER_TOKENS,
    )

    def check_answer(new_shot: ShotPlan) -> None:
        require(new_shot.role == shot["role"], "the role changed")
        check_shot(new_shot, product)

    new_shot = ask(mode, call, question, check_answer)
    return tidy_shot(new_shot, product)


def check_shot(shot: ShotPlan, product: dict) -> None:
    """Word limits, and the exact price."""
    screen_words = len(shot.on_screen_text.split())
    # On the cta, tidy_shot replaces this text with the product's name, so its length does not matter
    require(screen_words <= 6 or shot.role == "cta", f"{shot.role}: more than 6 words on screen")

    fewest_words = 6
    if shot.role == "cta":
        fewest_words = 1
    spoken_words = len(shot.voice_over.split())
    require(fewest_words <= spoken_words <= 12, f"{shot.role}: not 6 to 12 spoken words")

    text = f"{shot.on_screen_text} {shot.voice_over}"
    for match in PRICE.finditer(text):
        number = match.group(1) or match.group(2)
        is_right_price = float(number.replace(",", "")) == float(product["price"])
        require(is_right_price, f"{shot.role}: wrong price")
    require(not PRICE_IN_WORDS.search(text), f"{shot.role}: price is not in digits")


def tidy_shot(shot: ShotPlan, product: dict) -> ShotPlan:
    """The prices are right by now. Write them all the same way, and show the real name on the cta."""
    price = money(product["currency"], product["price"])
    shot.voice_over = PRICE.sub(price, shot.voice_over)
    if shot.role == "cta":
        # A very long name is cut after a whole word
        shot.on_screen_text = textwrap.shorten(product["title"], LONGEST_TITLE, placeholder="")
    else:
        shot.on_screen_text = PRICE.sub(price, shot.on_screen_text)
    return shot
