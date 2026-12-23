"""One typed question to a model. The agents never call each other and never spend anything: the workers read the answers and act.

`call` is the ledger's `call`, already told whom it is for. Agents get it as an argument, so they know nothing about the budget.
"""
from pathlib import Path
from typing import Callable

from pydantic import BaseModel

from app import integrations
from app.core.config import settings
from app.core.exceptions import BadResponse

Call = Callable[..., dict]


def strict_schema(model: type[BaseModel]) -> dict:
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


def ask(mode: str, call: Call, purpose: str, rules: str, facts: dict, images: list[Path], answer: type[BaseModel],
        room: int, check=lambda a: None) -> BaseModel:
    """A reply that breaks the schema or a rule in `check` counts as a failed attempt. `room` is the most tokens it may take."""
    model, schema = integrations.text_model(mode, vision=bool(images)), strict_schema(answer)

    def do(job):
        raw, tokens = model.ask(purpose, rules, facts, images, schema, room)
        parsed = answer.model_validate(raw)
        check(parsed)
        return parsed.model_dump(), tokens

    units = model.size(rules, facts, images, schema) + room
    return answer.model_validate(call(purpose, model.provider, model.model, units, model.limits, do))


def fit(mode: str, rules: str, facts: dict, key: str, answer: type[BaseModel], room: int) -> tuple[dict, bool]:
    """Shorten the descriptions and tags in facts[key] until the question fits in one minute's tokens. Also says if it does."""
    model = integrations.text_model(mode)
    for length in (600, 200, 100, 0):
        facts = {**facts, key: [{**row, "description": row["description"][:length], "tags": row["tags"][:length]} for row in facts[key]]}
        if model.size(rules, facts, [], strict_schema(answer)) + room <= settings.tokens_per_minute:
            return facts, True
    return facts, False


def need(ok: bool, problem: str) -> None:
    if not ok:
        raise BadResponse(problem)
