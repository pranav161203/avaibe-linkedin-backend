"""The AI gateway: every AI feature calls this module, never a service's client directly.

AI_PROVIDER picks the service (common.constants.ai.AI_PROVIDERS): "anthropic" (apps/ai/claude.py) or "openrouter"
(apps/ai/openrouter.py). Prompts, schemas and stored runs (AIRun) stay the same whichever is used.

Usage in a feature:

    from apps.ai import llm

    if not llm.configured():
        raise llm.not_configured()
    reply = llm.structured(MySchema, system, [{"role": "user", "content": prompt}], max_tokens=8000)
    reply.parsed, reply.input_tokens, reply.output_tokens, reply.cost

Call these through the module (llm.configured(), not an imported name), so tests can patch them in one place.
"""

from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel

from apps.ai import claude, openrouter
from common.conf import AI_DAILY_REQUESTS, AI_MODEL, AI_PROVIDER, CLAUDE_MODEL
from common.constants.ai import AI_PROVIDERS
from common.exceptions import AIError

RATE_LIMITED = "The AI service's usage limit was reached. Try again in a minute."


@dataclass
class Reply:
    parsed: BaseModel
    input_tokens: int
    output_tokens: int
    cost: Decimal  # USD, estimated


@dataclass
class Brief:
    """Current information for a prompt: from the web (Claude) or from the News page's sources."""

    text: str
    sources: list[dict]  # [{title, url}]
    input_tokens: int = 0
    output_tokens: int = 0
    searches: int = 0
    cost: Decimal = Decimal(0)


def provider() -> str:
    return AI_PROVIDER if AI_PROVIDER in AI_PROVIDERS else "anthropic"


def configured() -> bool:
    return openrouter.configured() if provider() == "openrouter" else claude.configured()


def model() -> str:
    return AI_MODEL if provider() == "openrouter" else CLAUDE_MODEL


FREE_DAILY_REQUESTS = 50  # OpenRouter's free tier, for ":free" models


def daily_requests() -> int | None:
    """Requests a day the AI service allows the whole site (AI_DAILY_REQUESTS, else 50 for a free OpenRouter model);
    None when there's no such limit."""
    if AI_DAILY_REQUESTS.isdigit() and int(AI_DAILY_REQUESTS) > 0:
        return int(AI_DAILY_REQUESTS)
    return FREE_DAILY_REQUESTS if provider() == "openrouter" and model().endswith(":free") else None


def key_hint() -> str | None:
    return openrouter.key_hint() if provider() == "openrouter" else claude.key_hint()


def searches_web() -> bool:
    return AI_PROVIDERS[provider()]["web_search"]


def not_configured() -> AIError:
    if provider() == "openrouter":
        detail = "The AI service is not configured. Set AI_API_KEY and AI_MODEL on the server."
    else:
        detail = "The AI service is not configured. Set ANTHROPIC_API_KEY on the server."
    return AIError("The AI service is not set up on this server yet.", superadmin_detail=detail)


def structured(
    schema: type[BaseModel],
    system: str,
    messages: list[dict],
    *,
    max_tokens: int,
    timeout: float = 180.0,
    effort: str | None = None,
    think: int | None = None,
    fallback: bool = False,
    rate_limited: str = RATE_LIMITED,
    refused: str = "The AI service declined this request. Rephrase it and try again.",
    incomplete: str = "The response was incomplete. Try again.",
) -> Reply:
    """One call whose answer must match `schema` (a pydantic model).
    - messages: [{"role", "content"}], content a string or blocks (text, base64 image, base64 PDF document).
    - effort and fallback are Claude's (thinking effort; another model answers if Claude declines); others ignore them.
    - think: OpenRouter's reasoning budget in tokens (0 = none, None = the model's default); Claude ignores it.
    Raises AIError with a message for the team."""
    if provider() == "openrouter":
        parsed, tin, tout, spent = openrouter.structured(
            schema,
            system,
            messages,
            max_tokens=max_tokens,
            timeout=timeout,
            think=think,
            rate_limited=rate_limited,
            refused=refused,
            incomplete=incomplete,
        )
        return Reply(parsed, tin, tout, spent)
    parsed, tin, tout = claude.structured(
        schema,
        system,
        messages,
        max_tokens=max_tokens,
        timeout=timeout,
        effort=effort,
        fallback=fallback,
        rate_limited=rate_limited,
        refused=refused,
        incomplete=incomplete,
    )
    return Reply(parsed, tin, tout, claude.cost(tin, tout))


def web_brief(
    system: str, prompt: str, *, location: dict, max_searches: int, max_tokens: int, timeout: float, effort: str, max_sources: int, refused: str
) -> Brief:
    """A brief written from a web search. Only when searches_web() is True (Claude)."""
    text, sources, tin, tout, searches = claude.web_brief(
        system,
        prompt,
        location=location,
        max_searches=max_searches,
        max_tokens=max_tokens,
        timeout=timeout,
        effort=effort,
        max_sources=max_sources,
        refused=refused,
    )
    return Brief(text, sources, tin, tout, searches, claude.cost(tin, tout, searches))
