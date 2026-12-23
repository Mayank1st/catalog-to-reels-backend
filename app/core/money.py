"""How a price is written everywhere: price tag, captions and screens. The voice says "200 Canadian dollars"."""


def money(currency: str, price: str) -> str:
    return f"{currency} {price.removesuffix('.00')}"
