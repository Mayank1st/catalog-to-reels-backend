"""How every agent asks its model one question and gets a checked answer.

The agents never call each other and never spend anything. The workers read the answers and act.
"""
from pathlib import Path
from typing import Callable

from pydantic import BaseModel

from app import integrations
from app.core.config import settings
from app.core.exceptions import BadResponse

# Makes one AI call within the budget: call(purpose, model, units, call_provider) -> result.
# workers/ledger_caller.py creates it
Call = Callable[..., dict]

# Limits that Groq's strict mode does not list as supported
UNSUPPORTED_LIMITS = {"minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems"}


class Question(BaseModel):
    """One question to a model."""

    purpose: str
    rules: str  # the prompt
    facts: dict  # the input data, sent as JSON
    images: list[Path] = []
    answer_type: type[BaseModel]
    max_answer_tokens: int


def ask(
    mode: str,
    call: Call,
    question: Question,
    check_answer: Callable[[BaseModel], None] | None = None,
) -> BaseModel:
    """Ask, and return the answer as a Pydantic object.

    An answer that breaks the schema, or a rule in `check_answer`, counts as a failed attempt.
    """
    model = integrations.text_model(mode, vision=bool(question.images))
    schema = strict_schema(question.answer_type)

    def call_model(job) -> tuple[dict, int | None]:
        raw_answer, tokens = model.ask(
            question.purpose,
            question.rules,
            question.facts,
            question.images,
            schema,
            question.max_answer_tokens,
        )
        answer = question.answer_type.model_validate(raw_answer)
        if check_answer:
            check_answer(answer)
        return answer.model_dump(), tokens

    question_tokens = model.size(question.rules, question.facts, question.images, schema)
    units = question_tokens + question.max_answer_tokens
    result = call(question.purpose, model, units, call_model)
    return question.answer_type.model_validate(result)


def strict_schema(model: type[BaseModel]) -> dict:
    """Pydantic's JSON schema in the strict form Groq wants: no extra fields, and no limits.

    The prompts state the limits, and Pydantic checks them in the answer.
    """
    return _make_strict(model.model_json_schema())


def _make_strict(node):
    """A schema is dicts and lists inside each other, so this function calls itself for each part."""
    if isinstance(node, list):
        return [_make_strict(item) for item in node]
    if not isinstance(node, dict):
        return node

    strict = {}
    for key, value in node.items():
        if key not in UNSUPPORTED_LIMITS:
            strict[key] = _make_strict(value)
    if node.get("type") == "object":
        strict["additionalProperties"] = False
    return strict


def shorten_to_fit(mode: str, question: Question, list_name: str) -> bool:
    """Shorten descriptions and tags in facts[list_name] until the question fits in one minute's tokens.

    Returns False if it is still too long without them.
    """
    model = integrations.text_model(mode)
    schema = strict_schema(question.answer_type)

    for length in (600, 200, 100, 0):
        shorter_rows = []
        for row in question.facts[list_name]:
            shorter_row = {
                **row,
                "description": row["description"][:length],
                "tags": row["tags"][:length],
            }
            shorter_rows.append(shorter_row)
        question.facts = {**question.facts, list_name: shorter_rows}

        question_tokens = model.size(question.rules, question.facts, [], schema)
        if question_tokens + question.max_answer_tokens <= settings.tokens_per_minute:
            return True
    return False


def require(is_ok: bool, problem: str) -> None:
    """Refuse the answer if a rule does not hold. The ledger then tries again."""
    if not is_ok:
        raise BadResponse(problem)
