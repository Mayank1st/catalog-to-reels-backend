"""mock.shop, Shopify's public demo store."""
from decimal import Decimal

import httpx

from app.schemas.catalog import ImportedProduct

URL = "https://mock.shop/api"
QUERY = """
{
  products(first: 100) {
    nodes {
      id title description tags publishedAt availableForSale
      featuredImage { url }
      priceRange { minVariantPrice { amount currencyCode } }
    }
  }
}
"""


def fetch_products() -> list[ImportedProduct]:
    response = httpx.post(URL, json={"query": QUERY}, timeout=30)
    response.raise_for_status()
    return parse(response.json())


def parse(reply: dict) -> list[ImportedProduct]:
    products = []
    for row_number, node in enumerate(reply["data"]["products"]["nodes"], start=1):
        if not node["featuredImage"]:
            continue  # no photo, no reel
        price = node["priceRange"]["minVariantPrice"]
        product = ImportedProduct(
            row=row_number,
            id=node["id"],
            title=node["title"],
            description=node["description"],
            price=f"{Decimal(price['amount']):.2f}",
            currency=price["currencyCode"],
            tags=",".join(node["tags"]),
            image_url=node["featuredImage"]["url"] + "?width=1400",
            published_at=node["publishedAt"],
            available=node["availableForSale"],
        )
        products.append(product)
    return products
