"""Suggest a topic and industry for a post from its caption.

Used when importing LinkedIn exports, which carry the caption but no topic. These are SUGGESTIONS:
posts get topic_suggested=True until someone opens and saves them. Simple keyword scoring, so it is
predictable and free. The topics are the company's own (its market profile, Settings -> Market); a company
without topics gets no topic suggestions.
"""

import re

from apps.workspace.services import market

OPENING = 200  # characters: the opening lines say what the post is really about

_HASHTAG = re.compile(r"#(\w+)", re.UNICODE)
_NOISE = [
    re.compile(r"#\w+", re.UNICODE),  # hashtags are kept separately and would skew topics (a country tag on everything)
    re.compile(r"https?://\S+|www\.\S+|\S+@\S+"),
]


def hashtags(caption: str) -> list[str]:
    return [f"#{t}" for t in _HASHTAG.findall(caption or "")]


def _clean(caption: str) -> str:
    text = caption or ""
    for rx in _NOISE:
        text = rx.sub(" ", text)
    return " ".join(text.split()).lower()


def _follow(company: str) -> str:
    """ "follow us" or "follow <company name>"."""
    return rf"follow (us|{re.escape(company.lower())})" if company else r"follow us"


def _score(text: str, patterns: list[str]) -> int:
    score = 0
    for p in patterns:
        if re.search(p, text):
            score += 1
            if re.search(p, text[:OPENING]):
                score += 1  # the opening line says what the post is really about
    return score


def _topic(caption: str) -> dict | None:
    p = market.profile()
    topics = p["topics"]
    text = _clean(caption)
    if not topics or not text:
        return None
    # The sign-off ("Learn more ...", "Follow <company> ...") is on most posts and says nothing about the topic
    body = re.sub(rf"(learn more|{_follow(p['company_name'])})[^\n]*", " ", text)
    for t in topics:
        if t["rule"] == "opening" and any(re.search(k, body[:OPENING]) for k in t["keywords"]):
            return t
    ranked = [t for t in topics if t["rule"] != "fallback"]
    scores = {t["name"]: _score(body, t["keywords"]) for t in ranked}
    for t in ranked:
        if t["covers"] and sum(1 for name in t["covers"] if scores.get(name)) >= 3:
            return t
    best = max(scores.values(), default=0)
    if best > 0:
        return next(t for t in ranked if scores[t["name"]] == best)
    return next((t for t in topics if t["rule"] == "fallback" and any(re.search(k, body) for k in t["keywords"])), None)


def suggest_topic(caption: str) -> str | None:
    t = _topic(caption)
    return t["name"] if t else None


def suggest(caption: str) -> dict[str, str | None]:
    t = _topic(caption)
    return {"topic": t["name"] if t else None, "industry": (t["industry"] or None) if t else None}
