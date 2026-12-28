"""What every news source returns, the errors it raises, and the text clean-up they share."""

import html
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import TypedDict
from urllib.parse import urlsplit

import httpx

USER_AGENT = "avaibe-linkedin-news/1.0"


class Article(TypedDict):
    title: str
    url: str
    source: str  # the publisher's name, e.g. "TechCrunch"
    published_at: str | None  # ISO 8601 in UTC
    summary: str
    image: str | None
    provider: str  # which of our sources found it: rss, newsdata, gnews, currents


class NewsSourceError(Exception):
    """A source could not answer (down, slow, bad key, unreadable reply). The News page shows the other sources."""


class QuotaError(NewsSourceError):
    """The source's plan limit is reached; ask it again later."""


def get(url: str, params: dict | None, timeout: float, headers: dict | None = None) -> httpx.Response:
    """GET with our User-Agent; network failures and slow answers become NewsSourceError. 429 is QuotaError.
    API keys go in headers, never in params: request addresses are written to the log."""
    try:
        r = httpx.get(url, params=params, timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT, **(headers or {})})
    except httpx.HTTPError as e:
        raise NewsSourceError(type(e).__name__) from e
    if r.status_code == 429:
        raise QuotaError("limit reached")
    if r.status_code >= 400:
        raise NewsSourceError(f"HTTP {r.status_code}")
    return r


def json_body(r: httpx.Response) -> dict:
    try:
        body = r.json()
    except ValueError as e:
        raise NewsSourceError("unreadable reply") from e
    if not isinstance(body, dict):
        raise NewsSourceError("unreadable reply")
    return body


_TAGS = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"\s+")
_OFFSET = re.compile(r"(\d{2}:\d{2}(?::\d{2})?) (?=[+-]\d{2}:?\d{2}$)")


def plain(text: str | None, limit: int | None = None) -> str:
    """HTML or entity-encoded text as one plain line, cut at a word boundary to limit characters."""
    out = _SPACES.sub(" ", html.unescape(_TAGS.sub(" ", html.unescape(text or "")))).strip()
    if limit and len(out) > limit:
        out = out[:limit].rsplit(" ", 1)[0].rstrip(",;:.-") + "…"
    return out


def domain(url: str) -> str:
    """The site an address is on, for sources that don't name the publisher: "https://www.example.com/a" -> "example.com"."""
    host = urlsplit(url).hostname or url
    return host.removeprefix("www.")


def to_iso(value: str | None) -> str | None:
    """A feed or API date (RFC 822, ISO 8601 or "2026-12-16 10:00:00 +0000") as ISO 8601 in UTC; None if unreadable."""
    if not value:
        return None
    value = _OFFSET.sub(r"\1", value.strip())  # "10:00:00 +0000" -> "10:00:00+0000"
    for parse in (parsedate_to_datetime, lambda v: datetime.fromisoformat(v.replace("Z", "+00:00"))):
        try:
            d = parse(value)
        except TypeError, ValueError, IndexError:
            continue
        return (d if d.tzinfo else d.replace(tzinfo=UTC)).astimezone(UTC).isoformat()
    return None
