"""Picks the 5 products to promote."""
from app.agents.base import Call, Question, ask, require, shorten_to_fit
from app.agents.prompts import PLANNER
from app.agents.schemas import Pick, Picks

MAX_ANSWER_TOKENS = 1500


def pick_products(mode: str, call: Call, products: list[dict]) -> list[Pick]:
    question = _make_question(products)
    while not shorten_to_fit(mode, question, "products"):
        # A very large catalog: leave out the oldest tenth. The newest products come first
        products = products[: len(products) * 9 // 10]
        question = _make_question(products)

    photo_by_product_id = {product["product_id"]: product["photo"] for product in products}

    def check_answer(answer: Picks) -> None:
        _check_picks(answer, photo_by_product_id)

    return ask(mode, call, question, check_answer).picks


def _make_question(products: list[dict]) -> Question:
    return Question(
        purpose="planner",
        rules=PLANNER,
        facts={"products": products},
        answer_type=Picks,
        max_answer_tokens=MAX_ANSWER_TOKENS,
    )


def _check_picks(answer: Picks, photo_by_product_id: dict[int, str]) -> None:
    photos = set()
    for pick in answer.picks:
        is_in_catalog = pick.product_id in photo_by_product_id
        require(is_in_catalog, "picked a product that is not in this catalog")
        photos.add(photo_by_product_id[pick.product_id])
    require(len(photos) == 5, "picked the same product or photo twice")

    ranks = sorted(pick.rank for pick in answer.picks)
    require(ranks == [1, 2, 3, 4, 5], "ranks are not 1 to 5")
