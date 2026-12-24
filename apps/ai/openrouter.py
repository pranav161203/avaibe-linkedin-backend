"""OpenRouter: the AI service when AI_PROVIDER is "openrouter" (AI_API_KEY, AI_MODEL; ":free" models cost nothing).

One HTTPS endpoint (OpenAI-style chat completions) for hundreds of models. Features never call it directly: they go
through apps/ai/llm.py. Messages arrive in the app's (Anthropic-style) block format and are converted here; answers
are checked against the same pydantic schema as Claude's, and one wrong answer is sent back once for correction.

OpenRouter has no web search for free: llm.searches_web() is False, so research reads the News page's sources.
"""

import json
import re
from decimal import Decimal

import httpx
from pydantic import BaseModel, ValidationError

from common.conf import AI_API_KEY, AI_MODEL
from common.constants.ai import OPENROUTER_URL
from common.exceptions import AIError

CONFIG_PROBLEM = "The AI service is unavailable due to a configuration issue. Contact your company owner."
JSON_ONLY = (
    "\n\nAnswer with one JSON object that matches the response schema, and nothing else. Fill every field as its"
    " description asks, including how many items a list should have; leave a list empty only when its description allows it."
)


def configured() -> bool:
    return bool(AI_API_KEY and AI_MODEL)


def key_hint() -> str | None:
    return f"…{AI_API_KEY[-4:]}" if len(AI_API_KEY) >= 8 else None


def _content(content: str | list[dict]) -> str | list[dict]:
    """The app's content blocks (text, base64 image, base64 PDF document) in OpenRouter's format."""
    if isinstance(content, str):
        return content
    out: list[dict] = []
    for b in content:
        if b["type"] == "text":
            out.append({"type": "text", "text": b["text"]})
        elif b["type"] == "image":
            src = b["source"]
            out.append({"type": "image_url", "image_url": {"url": f"data:{src['media_type']};base64,{src['data']}"}})
        elif b["type"] == "document":
            out.append({"type": "file", "file": {"filename": "attachment.pdf", "file_data": f"data:application/pdf;base64,{b['source']['data']}"}})
    return out


def _has_file(messages: list[dict]) -> bool:
    return any(isinstance(m["content"], list) and any(b["type"] == "file" for b in m["content"]) for m in messages)


def _error(status: int, message: str, rate_limited: str) -> AIError:
    if status == 401:
        return AIError(CONFIG_PROBLEM, superadmin_detail="The OpenRouter API key was rejected. Check AI_API_KEY on the server.")
    if status == 402:
        return AIError(CONFIG_PROBLEM, superadmin_detail="The OpenRouter account is out of credit for this model (AI_MODEL).")
    if status == 403:
        return AIError("The AI service declined this request. Rephrase it and try again.")
    if status == 404:
        return AIError(
            "The AI model can't handle this request (for example an attached image or PDF). Remove the attachment or try again later.",
            superadmin_detail=f"OpenRouter has no provider for AI_MODEL that accepts this request: {message}",
        )
    if status == 429:
        if "per-day" in message or "per day" in message:
            return AIError("The free AI's daily limit was reached. It resets at midnight UTC.")
        return AIError(rate_limited)
    if status == 400:
        return AIError(f"The AI service rejected the request: {message}")
    return AIError(f"The AI service is unavailable right now (HTTP {status}). Try again shortly.")


def _call(body: dict, timeout: float, rate_limited: str) -> dict:
    try:
        r = httpx.post(OPENROUTER_URL, json=body, timeout=timeout, headers={"Authorization": f"Bearer {AI_API_KEY}", "X-Title": "LinkedIn workbench"})
    except httpx.TimeoutException:
        raise AIError("The AI service took too long to answer. Try again.")
    except httpx.HTTPError:
        raise AIError("Couldn't reach the AI service. Check the internet connection and try again.")
    try:
        data = r.json()
    except ValueError:
        data = {}
    err = data.get("error") if isinstance(data, dict) else None
    if r.status_code >= 400 or err:
        err = err if isinstance(err, dict) else {}
        raise _error(int(err.get("code") or r.status_code), str(err.get("message") or r.reason_phrase), rate_limited)
    return data


def _json_text(text: str) -> str:
    """The JSON object in an answer, without the code fences or words some models put around it."""
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 and end > start else text


def _scrap(x) -> bool:
    """A list item that is no text at all: no words (", "), or a chunk of the model's own JSON ('{"title": ...')."""
    return isinstance(x, str) and (not any(c.isalnum() for c in x) or '{"' in x or bool(re.search(r'"\w+":\s*["\[{]', x)))


def _tidy(s: str, item: bool = False) -> str:
    """Leftovers some free models leave in text: a field name on the last line ("...\n\ndraft_text"), and in list items
    a leading "/", ", " or "Send:" ("/tip", ", Send: Try...")."""
    s = re.sub(r"\n+\s*[a-z]+(?:_[a-z]+)+\s*$", "", s)
    return re.sub(r"^(?:[\s,;/]+|Send:\s*)+", "", s) if item else s


def _without_scraps(text: str):
    """The answer as JSON, minus list items that are scraps (see _scrap): some free models write lists as [", "] or
    paste raw JSON into one item. A list left empty then fails the schema's own checks (one correction round)."""

    def clean(v):
        if isinstance(v, str):
            return _tidy(v)
        if isinstance(v, list):
            return [_tidy(x, item=True) if isinstance(x, str) else clean(x) for x in v if not _scrap(x)]
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items()}
        return v

    try:
        return clean(json.loads(text))
    except ValueError:
        return text  # not JSON: model_validate reports it as a ValidationError, like any wrong answer


def _trimmed(data, errors: list[dict]) -> bool:
    """Cut lists that are only too long down to the schema's limit, in place. True when that was every problem, so the
    answer can be used without asking the model again (a correction round repeats the whole wait)."""
    if not isinstance(data, dict) or not all(e["type"] == "too_long" and isinstance(e.get("ctx", {}).get("max_length"), int) for e in errors):
        return False
    try:
        for e in errors:
            node = data
            for k in e["loc"][:-1]:
                node = node[k]
            node[e["loc"][-1]] = node[e["loc"][-1]][: e["ctx"]["max_length"]]
    except KeyError, IndexError, TypeError:
        return False
    return True


def structured(
    schema: type[BaseModel],
    system: str,
    messages: list[dict],
    *,
    max_tokens: int,
    timeout: float,
    think: int | None = None,
    rate_limited: str,
    refused: str,
    incomplete: str,
) -> tuple[BaseModel, int, int, Decimal]:
    """One answer that must match `schema`. Returns (parsed answer, input tokens, output tokens, cost in USD).
    think: how many tokens a reasoning model may think first (0 = none, None = its default)."""
    sent = [{"role": "system", "content": system + JSON_ONLY}] + [{"role": m["role"], "content": _content(m["content"])} for m in messages]
    body: dict = {
        "model": AI_MODEL,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()}},
        "provider": {"require_parameters": True},  # only providers that keep to the schema
        "usage": {"include": True},
    }
    if think is not None:
        body["reasoning"] = {"max_tokens": think} if think else {"enabled": False}
    if _has_file(sent):
        body["plugins"] = [{"id": "file-parser", "pdf": {"engine": "pdf-text"}}]  # the free PDF reader
    tin = tout = 0
    spent = Decimal(0)
    for attempt in range(2):
        data = _call({**body, "messages": sent}, timeout, rate_limited)
        usage = data.get("usage") or {}
        tin += usage.get("prompt_tokens") or 0
        tout += usage.get("completion_tokens") or 0
        spent += Decimal(str(usage.get("cost") or 0))
        choice = (data.get("choices") or [{}])[0]
        reason = choice.get("finish_reason")
        text = (choice.get("message") or {}).get("content") or ""
        if reason == "content_filter":
            raise AIError(refused)
        if reason == "length" or not text.strip():
            raise AIError(incomplete)
        data = _without_scraps(_json_text(text))
        try:
            return schema.model_validate(data), tin, tout, spent
        except ValidationError as e:
            errors = e.errors()
        if _trimmed(data, errors):
            try:
                return schema.model_validate(data), tin, tout, spent
            except ValidationError as e:
                errors = e.errors()
        if attempt:
            raise AIError("The AI's answer could not be read. Try again.")
        problems = json.dumps([{"where": ".".join(map(str, x["loc"])), "problem": x["msg"]} for x in errors[:8]])
        sent += [
            {"role": "assistant", "content": text},
            {"role": "user", "content": f"That answer does not match the response schema: {problems}. Send the corrected JSON object only."},
        ]
    raise AssertionError("unreachable")
