"""Anthropic (Claude) API: the AI service when AI_PROVIDER is "anthropic".

The only module that talks to the Anthropic SDK. Features never call it directly: they go through apps/ai/llm.py,
which picks the service. The API key stays server-side (ANTHROPIC_API_KEY); the model is CLAUDE_MODEL.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal

from pydantic import BaseModel

from common.conf import ANTHROPIC_API_KEY, CLAUDE_MODEL
from common.exceptions import AIError

# USD per million tokens (input, output). Thinking tokens are billed as output.
PRICES = {
    "claude-opus-5-5": (Decimal("4"), Decimal("20")),
    "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}

PRICE_PER_SEARCH = Decimal("0.01")  # USD per web search, on top of tokens

FALLBACK_BETA = "server-side-fallback-2026-07-01"

RATE_LIMITED = "Claude's usage limit was reached. Try again in a minute."


def configured() -> bool:
    return bool(ANTHROPIC_API_KEY)


def key_hint() -> str | None:
    return f"…{ANTHROPIC_API_KEY[-4:]}" if len(ANTHROPIC_API_KEY) >= 8 else None


def client(timeout: float):
    """An Anthropic client with the server's key. Imported lazily: the SDK is only needed when Claude is used."""
    import anthropic

    return anthropic.Anthropic(api_key=ANTHROPIC_API_KEY, timeout=timeout, max_retries=2)


@contextmanager
def api_errors(rate_limited: str, bad_request: str = "Claude rejected the request: {message}") -> Iterator[None]:
    """Turn the SDK's exceptions into AIError with a message the team can act on."""
    import anthropic

    try:
        yield
    except anthropic.AuthenticationError:
        raise AIError(
            "The AI service is unavailable due to a configuration issue. Contact your company owner.",
            superadmin_detail="The Anthropic API key was rejected. Check ANTHROPIC_API_KEY on the server.",
        )
    except anthropic.PermissionDeniedError:
        raise AIError(
            "The AI service is unavailable due to a configuration issue. Contact your company owner.",
            superadmin_detail="The Anthropic API key does not have access to the configured model (CLAUDE_MODEL).",
        )
    except anthropic.RateLimitError:
        raise AIError(rate_limited)
    except anthropic.BadRequestError as e:
        raise AIError(bad_request.format(message=e.message))
    except anthropic.APIConnectionError:
        raise AIError("Couldn't reach Claude. Check the internet connection and try again.")
    except anthropic.APIStatusError as e:
        raise AIError(f"Claude is unavailable right now (HTTP {e.status_code}). Try again shortly.")


def cost(input_tokens: int, output_tokens: int, searches: int = 0) -> Decimal:
    pin, pout = PRICES.get(CLAUDE_MODEL, PRICES["claude-opus-5-5"])
    return (pin * input_tokens + pout * output_tokens) / Decimal(1_000_000) + PRICE_PER_SEARCH * searches


def _billed_input_tokens(usage) -> int:
    """Input tokens weighted by price: cache writes cost 1.25x, cache reads 0.1x (so the stored cost stays honest)."""
    written = getattr(usage, "cache_creation_input_tokens", 0) or 0
    read = getattr(usage, "cache_read_input_tokens", 0) or 0
    return round(usage.input_tokens + 1.25 * written + 0.1 * read)


def structured(
    schema: type[BaseModel],
    system: str,
    messages: list[dict],
    *,
    max_tokens: int,
    timeout: float,
    effort: str | None,
    fallback: bool,
    rate_limited: str,
    refused: str,
    incomplete: str,
) -> tuple[BaseModel, int, int]:
    """One call whose answer must match `schema`. Returns (parsed answer, billed input tokens, output tokens).
    fallback: if Claude declines on safety grounds, the API answers with another model in the same call."""
    kwargs: dict = {"model": CLAUDE_MODEL, "max_tokens": max_tokens, "system": system, "messages": messages, "output_format": schema}
    if effort:
        kwargs["output_config"] = {"effort": effort}
    with api_errors(rate_limited):
        if fallback:
            resp = client(timeout).beta.messages.parse(**kwargs, betas=[FALLBACK_BETA], fallbacks="default")
        else:
            resp = client(timeout).messages.parse(**kwargs)
    if resp.stop_reason == "refusal":
        raise AIError(refused)
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        raise AIError(incomplete)
    return resp.parsed_output, _billed_input_tokens(resp.usage), resp.usage.output_tokens


def web_brief(
    system: str, prompt: str, *, location: dict, max_searches: int, max_tokens: int, timeout: float, effort: str, max_sources: int, refused: str
) -> tuple[str, list[dict], int, int, int]:
    """Claude with its web search tool writes a brief. Returns (brief, sources [{title, url}], billed input tokens,
    output tokens, searches made). The brief is "" when nothing was found."""
    messages: list[dict] = [{"role": "user", "content": prompt}]
    tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": max_searches, "user_location": location}]
    tin = tout = searches = 0
    with api_errors(RATE_LIMITED, bad_request="Web search was rejected: {message}"):
        for _ in range(4):  # pause_turn: the server's search loop can pause; re-send to let it resume
            resp = client(timeout).messages.create(
                model=CLAUDE_MODEL, max_tokens=max_tokens, system=system, messages=messages, tools=tools, output_config={"effort": effort}
            )
            tin += _billed_input_tokens(resp.usage)
            tout += resp.usage.output_tokens
            stu = getattr(resp.usage, "server_tool_use", None)
            searches += (getattr(stu, "web_search_requests", 0) or 0) if stu else 0
            if resp.stop_reason != "pause_turn":
                break
            messages = [messages[0], {"role": "assistant", "content": resp.content}]
    if resp.stop_reason == "refusal":
        raise AIError(refused)

    parts: list[str] = []
    sources: dict[str, str] = {}
    for block in resp.content:
        if block.type == "text":
            parts.append(block.text)
            for c in getattr(block, "citations", None) or []:
                url = getattr(c, "url", None)
                if url:
                    sources.setdefault(url, getattr(c, "title", None) or url)
        elif block.type == "web_search_tool_result" and isinstance(block.content, list):
            # Results the search returned (success is a list; an error is an object and is skipped)
            for r in block.content:
                url = getattr(r, "url", None)
                if url and len(sources) < max_sources:
                    sources.setdefault(url, getattr(r, "title", None) or url)
    return "".join(parts).strip(), [{"title": t, "url": u} for u, t in list(sources.items())[:max_sources]], tin, tout, searches
