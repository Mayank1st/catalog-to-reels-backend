"""Picks the 5 products to promote."""
from app.agents import base
from app.agents.base import Call
from app.agents.prompts import PLANNER
from app.agents.schemas import Pick, Picks


def plan(mode: str, call: Call, products: list[dict]) -> list[Pick]:
    facts, fits = base.fit(mode, PLANNER, {"products": products}, "products", Picks, 1500)
    while not fits:  # a very large catalog: leave out the oldest
        products = products[:len(products) * 9 // 10]
        facts, fits = base.fit(mode, PLANNER, {"products": products}, "products", Picks, 1500)
    photos = {p["product_id"]: p["photo"] for p in products}

    def check(a: Picks):
        ids = [p.product_id for p in a.picks]
        base.need(set(ids) <= photos.keys(), "picked a product that is not in this catalog")
        base.need(len({photos[i] for i in ids}) == 5, "picked the same product or photo twice")
        base.need(sorted(p.rank for p in a.picks) == [1, 2, 3, 4, 5], "ranks are not 1 to 5")

    return base.ask(mode, call, "planner", PLANNER, facts, [], Picks, 1500, check).picks
