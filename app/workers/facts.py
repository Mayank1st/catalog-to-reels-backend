"""What the agents are told about products and shots. These become JSON in the prompt, so they are dicts."""
from app.models import Product, Reel, Shot


def get_product_facts(product: Product) -> dict:
    return {
        "title": product.title,
        "description": product.description[:600],
        "price": product.price,
        "currency": product.currency,
        "tags": product.tags[:200],
    }


def get_planner_facts(product: Product) -> dict:
    is_photo_card = product.cutout_path.endswith(".card.png")
    return {
        "product_id": product.id,
        **get_product_facts(product),
        "published_at": product.published_at,
        "photo": product.photo_hash,
        "photo_size": product.photo_size,
        "clean_cutout": not is_photo_card,
    }


def get_budget_facts(shot: Shot, reel: Reel, product: Product) -> dict:
    return {
        "shot_id": shot.id,
        "product_rank": reel.rank,
        "product": product.title,
        "description": product.description[:200],
        "tags": product.tags[:200],
        "role": shot.role,
        "on_screen_text": shot.on_screen_text,
        "motion_prompt": shot.motion_prompt,
        "cheap_motion": shot.cheap_motion,
    }
