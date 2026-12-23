"""mock.shop, Shopify's public demo store."""
from decimal import Decimal

import httpx

QUERY = """{ products(first: 100) { nodes { id title description tags publishedAt availableForSale
  featuredImage { url } priceRange { minVariantPrice { amount currencyCode } } } } }"""


def products() -> list[dict]:
    r = httpx.post("https://mock.shop/api", json={"query": QUERY}, timeout=30)
    r.raise_for_status()
    return parse(r.json())


def parse(reply: dict) -> list[dict]:
    return [{"row": i, "id": n["id"], "title": n["title"], "description": n["description"],
             "price": f"{Decimal(n['priceRange']['minVariantPrice']['amount']):.2f}",
             "currency": n["priceRange"]["minVariantPrice"]["currencyCode"], "tags": ",".join(n["tags"]),
             "image_url": n["featuredImage"]["url"] + "?width=1400", "published_at": n["publishedAt"], "available": n["availableForSale"]}
            for i, n in enumerate(reply["data"]["products"]["nodes"], 1) if n["featuredImage"]]
