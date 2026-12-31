"""The News page: the latest news for a topic from every source that is on, merged into one list, newest first.

Each source has its own rules (common.constants.news.NEWS_SOURCES), because the free plans differ widely:
- "live" sources (the publishers' RSS feeds, no limits) are asked when a topic is opened and kept in memory for
  their refresh interval.
- "stored" sources (the news APIs: NewsData.io, GNews, Currents; on when their key is set, common.conf.news_keys) are
  saved in the database. One request serves every company that asks for the same topic and countries; a source is
  asked again only when its saved list is older than its refresh interval and its budgets (per day, per 30 days, per
  window, counted from NewsFetch) have room. A source that answered "limit reached" rests for its pause.
A source that fails or is slow is left out and named in "sources"; the others still show.

When a person starts a post from an article, the post keeps the headline and link (the frontend passes them).
"""

import hashlib
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.core.cache import cache
from django.db.models import Max

from common.conf import news_keys
from common.constants.markets import COUNTRIES
from common.constants.news import (
    NEWS_API_KEYWORDS,
    NEWS_API_RESERVED,
    NEWS_FAILED_RETRY_MINUTES,
    NEWS_FETCH_LOG_DAYS,
    NEWS_MAX_AGE_DAYS,
    NEWS_MAX_ARTICLES,
    NEWS_MAX_COUNTRIES,
    NEWS_NOISE_WORDS,
    NEWS_SOURCE_TIMEOUT,
    NEWS_SOURCES,
    NEWS_SUMMARY_CHARS,
    NEWS_TOPICS,
)
from common.timeutil import now_utc
from core.models import NewsArticle, NewsFetch
from services.news import apitube, currents, gnews, newsdata, rss
from services.news.base import Article, NewsSourceError, QuotaError

log = logging.getLogger(__name__)

LIMIT_NOTE = "Limit reached"
_TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|mc_|ref$|cmp$)")
_PLAIN_WORD = re.compile(r"^[A-Za-z0-9]+$")
_NOISE = re.compile(r"\b(" + "|".join(NEWS_NOISE_WORDS) + r")\b", re.I)


def topics(profile: dict) -> dict:
    """The topics to offer, the label of the company's market (None when it has no target countries, which hides the
    market topic and the market switch)."""
    market = profile["target_label"] if profile["target_countries"] else None
    return {
        "topics": [
            {"key": k, "label": t["label"], "worldwide_only": bool(t.get("feeds_only"))} for k, t in NEWS_TOPICS.items() if k != "market" or market
        ],
        "market_label": market,
    }


def feed_key(topic: str, scope: str, countries: list[str], keywords: list[str]) -> str:
    """Names one list of news: the same topic, scope, countries and keywords share it, whichever company asks."""
    return hashlib.sha256("|".join([topic, scope, ",".join(countries), ",".join(keywords)]).encode()).hexdigest()


def latest(topic: str, scope: str, profile: dict, ask_apis: bool = True) -> dict:
    """Up to NEWS_MAX_ARTICLES articles about topic, worldwide (scope "world") or from the company's target countries
    ("market"). Sources are asked only when their rules say so; the rest comes from memory and the database.
    ask_apis=False reads the feeds and what the news APIs already saved, without asking them (no quota spent)."""
    countries = profile["target_countries"][:NEWS_MAX_COUNTRIES]
    if topic == "market":
        scope = "market"
    if (scope == "market" and not countries) or NEWS_TOPICS[topic].get("feeds_only"):
        scope = "world"
    where = countries if scope == "market" else []
    keywords = _keywords(topic, profile)
    key = feed_key(topic, scope, where, keywords)
    now = now_utc()

    live_key = f"news:live:{key}"
    live = cache.get(live_key)
    due = [p for p in _stored_sources(topic) if ask_apis and _due(p, key, now)]
    calls = [] if live else _rss_calls(topic, scope, where, keywords)
    calls += [(p, _api_call(p, keywords, where), None) for p in due]
    with ThreadPoolExecutor(max_workers=max(1, len(calls))) as pool:
        answers = list(pool.map(lambda c: _ask(*c), calls))

    if not live:
        rss_answers = [(arts, note) for p, arts, note in answers if p == "rss"]
        live = {
            "articles": [a for arts, _ in rss_answers if arts for a in arts],
            "ok": any(arts is not None for arts, _ in rss_answers) or not rss_answers,
            "note": next((n for _, n in rss_answers if n), None),
            "updated_at": now.isoformat(),
        }
        cache.set(live_key, live, NEWS_SOURCES["rss"]["refresh_minutes"] * 60)
    for provider, articles, note in answers:
        if provider != "rss":
            _save(provider, key, topic, scope, where, articles, note, now)

    stored = _stored_articles(key)
    articles = _merge([a for a in live["articles"] + stored if _relevant(a, topic)])
    counts: dict[str, int] = {}
    for a in articles:
        counts[a["provider"]] = counts.get(a["provider"], 0) + 1
    sources = [
        {
            "key": "rss",
            "name": NEWS_SOURCES["rss"]["label"],
            "count": counts.get("rss", 0),
            "ok": live["ok"],
            "note": live["note"],
            "updated_at": live["updated_at"],
        }
    ]
    sources += [_stored_status(p, key, counts.get(p, 0)) for p in _stored_sources(topic)]
    return {"topic": topic, "scope": scope, "articles": articles, "sources": sources}


# ------------------------------------------------------------------ what to ask


def _on(provider: str) -> bool:
    return NEWS_SOURCES[provider]["mode"] == "live" or bool(news_keys().get(provider))


def _stored_sources(topic: str | None = None) -> list[str]:
    """The stored sources that are on, and (given a topic) that cover it. A feeds-only topic asks none."""
    if topic and NEWS_TOPICS[topic].get("feeds_only"):
        return []
    return [p for p, r in NEWS_SOURCES.items() if r["mode"] == "stored" and _on(p) and (topic is None or not r.get("topics") or topic in r["topics"])]


def _keywords(topic: str, profile: dict) -> list[str]:
    """What the topic searches for. The market topic leads with the company's own target industries."""
    words = NEWS_TOPICS[topic]["keywords"]
    if topic == "market":
        words = list(dict.fromkeys([*profile["industry_keywords"], *words]))
    return words


def _api_query(keywords: list[str]) -> str:
    """The first few keywords as one news API search, joined with OR. Anything but a plain word goes in quotes: the
    APIs read "e-learning" unquoted as a syntax error or as NOT learning."""
    return " OR ".join(k if _PLAIN_WORD.match(k) else f'"{k}"' for k in keywords[:NEWS_API_KEYWORDS])


def _rss_calls(topic: str, scope: str, countries: list[str], keywords: list[str]) -> list[tuple[str, Callable[[], list[Article]], re.Pattern | None]]:
    """(provider, call, keyword filter or None) per feed. Worldwide, a topic reads its own feeds, where every item
    counts; for a market, its countries' business and technology feeds: every item for the market topic, only the
    ones about the topic otherwise."""
    if scope == "market":
        feeds = [f for c in countries for f in COUNTRIES.get(c, {}).get("news_feeds", [])]
        match = None if topic == "market" else _matcher(keywords)
    else:
        feeds, match = NEWS_TOPICS[topic]["feeds"], None
    return [("rss", lambda url=url: rss.fetch(url, NEWS_SOURCE_TIMEOUT, NEWS_SUMMARY_CHARS), match) for url in dict.fromkeys(feeds)]


def _api_call(provider: str, keywords: list[str], countries: list[str]) -> Callable[[], list[Article]]:
    key, query, t, n = news_keys()[provider], _api_query(keywords), NEWS_SOURCE_TIMEOUT, NEWS_SUMMARY_CHARS
    first = countries[0] if countries else None
    if provider == "newsdata":
        return lambda: newsdata.search(key, query, countries, t, n)
    if provider == "gnews":
        return lambda: gnews.search(key, query, first, t, n)
    if provider == "apitube":
        return lambda: apitube.search(key, query, countries, t, n)
    return lambda: currents.search(key, keywords[0], first, t, n)


def _matcher(keywords: list[str]) -> re.Pattern:
    return re.compile(r"\b(" + "|".join(re.escape(k) for k in keywords) + r")\b", re.IGNORECASE)


# ------------------------------------------------------------------ the rules of stored sources


def _due(provider: str, key: str, now: datetime) -> bool:
    """Ask a stored source now? Only when its list is stale, it isn't resting after "limit reached", every budget has
    room, and no other request is asking it for the same list (a lock, so two page views don't both spend)."""
    rules = NEWS_SOURCES[provider]
    last = NewsFetch.objects.filter(feed_key=key, provider=provider).order_by("-fetched_at").first()
    if last:
        wait = rules["refresh_minutes"] if last.ok else NEWS_FAILED_RETRY_MINUTES
        if now - last.fetched_at < timedelta(minutes=wait):
            return False
    requests = NewsFetch.objects.filter(provider=provider)
    pause = rules.get("pause_seconds")
    if pause and requests.filter(note=LIMIT_NOTE, fetched_at__gte=now - timedelta(seconds=pause)).exists():
        return False
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    budgets = [("per_day", midnight), ("per_30_days", now - timedelta(days=30))]
    for name, since in budgets:
        if name in rules and requests.filter(fetched_at__gte=since).count() >= rules[name]:
            return False
    if "per_window" in rules:
        most, minutes = rules["per_window"]
        if requests.filter(fetched_at__gte=now - timedelta(minutes=minutes)).count() >= most:
            return False
    return cache.add(f"news:asking:{provider}:{key}", True, 60)


def _ask(provider: str, call: Callable[[], list[Article]], match: re.Pattern | None) -> tuple[str, list[Article] | None, str | None]:
    """One request: (provider, its articles or None, why it gave none). Never raises; runs in a worker thread, so it
    must not touch the database."""
    try:
        articles = call()
    except QuotaError:
        log.warning("news source %s: limit reached", provider)
        return provider, None, LIMIT_NOTE
    except NewsSourceError as e:
        log.warning("news source %s: %s", provider, e)
        return provider, None, "Not available right now"
    if match:
        articles = [a for a in articles if match.search(f"{a['title']} {a['summary']}")]
    return provider, articles, None


def _save(
    provider: str, key: str, topic: str, scope: str, countries: list[str], articles: list[Article] | None, note: str | None, now: datetime
) -> None:
    """Log the request (the budgets count it) and keep its articles; drop what is past its keeping time."""
    NewsFetch.objects.create(provider=provider, feed_key=key, fetched_at=now, ok=articles is not None, articles=len(articles or []), note=note or "")
    if articles:
        NewsArticle.objects.bulk_create(
            [
                NewsArticle(
                    feed_key=key,
                    provider=provider,
                    topic=topic,
                    scope=scope,
                    countries=",".join(countries),
                    url=a["url"][:1000],
                    title=a["title"][:500],
                    source=a["source"][:200],
                    published_at=a["published_at"],
                    summary=a["summary"],
                    image=(a["image"] or "")[:1000] or None,
                    fetched_at=now,
                )
                for a in articles
            ],
            update_conflicts=True,
            unique_fields=["feed_key", "provider", "url"],
            update_fields=["title", "source", "published_at", "summary", "image", "fetched_at"],
        )
    NewsArticle.objects.filter(fetched_at__lt=now - timedelta(days=NEWS_MAX_AGE_DAYS)).delete()
    NewsFetch.objects.filter(fetched_at__lt=now - timedelta(days=NEWS_FETCH_LOG_DAYS)).delete()


def _stored_articles(key: str) -> list[Article]:
    rows = NewsArticle.objects.filter(feed_key=key, provider__in=_stored_sources()).order_by("-published_at")[: NEWS_MAX_ARTICLES * 2]
    return [
        Article(
            title=r.title,
            url=r.url,
            source=r.source,
            published_at=r.published_at.isoformat() if r.published_at else None,
            summary=r.summary,
            image=r.image,
            provider=r.provider,
        )
        for r in rows
    ]


def _stored_status(provider: str, key: str, count: int) -> dict:
    """How a stored source stands for this list: when it last brought news, and why the last request failed."""
    fetches = NewsFetch.objects.filter(feed_key=key, provider=provider)
    last_ok = fetches.filter(ok=True).aggregate(at=Max("fetched_at"))["at"]
    last = fetches.order_by("-fetched_at").first()
    return {
        "key": provider,
        "name": NEWS_SOURCES[provider]["label"],
        "count": count,
        "ok": bool(last and last.ok) or (count > 0),
        "note": (last.note or None) if last and not last.ok else None,
        "updated_at": last_ok.isoformat() if last_ok else None,
    }


# ------------------------------------------------------------------ one list from many sources


def _relevant(a: Article, topic: str) -> bool:
    """Not a game or horoscope, and (for a topic whose keyword search is noisy) a news API story whose headline is
    about the topic. Publisher feeds are about their topic already."""
    if _NOISE.search(a["title"]):
        return False
    words = NEWS_TOPICS[topic].get("api_title_words")
    return a["provider"] == "rss" or not words or bool(re.search(rf"\b({words})\b", a["title"], re.I))


def _merge(articles: list[Article]) -> list[Article]:
    """One copy of each story (same address, or the same headline from another source), dropping ones older than
    NEWS_MAX_AGE_DAYS; newest first, then the ones without a date. Publisher feeds are about their topic while a news
    API keyword search also returns stories that only mention a word, so feed articles get the places first, all but
    NEWS_API_RESERVED of them; API results fill the rest."""
    oldest = (now_utc() - timedelta(days=NEWS_MAX_AGE_DAYS)).isoformat()
    # A copy with a summary and a picture beats a bare one
    ranked = sorted(articles, key=lambda a: (not a["summary"], not a["image"]))
    seen: set[str] = set()
    out: list[Article] = []
    for a in ranked:
        if a["published_at"] and a["published_at"] < oldest:
            continue
        keys = {_address(a["url"]), _headline(a["title"])}
        if keys & seen:
            continue
        seen |= keys
        out.append(a)
    out.sort(key=lambda a: a["published_at"] or "", reverse=True)
    feeds = [a for a in out if a["provider"] == "rss"][: NEWS_MAX_ARTICLES - NEWS_API_RESERVED]
    rest = [a for a in out if a["provider"] != "rss"][: NEWS_MAX_ARTICLES - len(feeds)]
    return sorted(feeds + rest, key=lambda a: a["published_at"] or "", reverse=True)


def _address(url: str) -> str:
    """An address without tracking parameters, fragment, "www." or a trailing slash, so copies compare equal."""
    p = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(p.query) if not _TRACKING.match(k)])
    return urlunsplit(("", (p.hostname or "").removeprefix("www."), p.path.rstrip("/"), query, ""))


def _headline(title: str) -> str:
    return "title:" + " ".join(re.findall(r"[a-z0-9]+", title.lower())[:12])
