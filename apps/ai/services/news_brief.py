"""Research from the News page's sources, for AI services that can't search the web (llm.searches_web() is False).

Instead of a web search, the latest articles on the company's news topics (its market and every topic on the News page)
are read through apps.news, with the same rules and budgets as the News page, and given to the model as a dated list
with links. Each topic's articles from the company's target countries come first, worldwide ones after. No AI call is
spent on it, which matters on free plans with a small daily limit.
"""

import re

from apps.ai.llm import Brief
from apps.analytics.services.similar import tokens
from apps.news import services as news
from apps.workspace.services import market
from common.constants.ai import NEWS_BRIEF_ARTICLES, NEWS_BRIEF_IDEA_ARTICLES, NEWS_BRIEF_TREND_ARTICLES, TREND_LINKEDIN_ARTICLES, TREND_SKIP_TOPICS
from common.constants.markets import COUNTRIES

STORY_SHARED_WORDS = 5  # an idea built on a story shares at least this many telling words with it (measured: 5-14; others 3 at most)
MIN_SHARED_WORDS = 2  # an article must share at least this many telling words with the draft
COMMON_SHARE = 0.15  # a word in more than this share of the articles says little about any one of them
# Everyday words that news and drafts share without being about the same thing (on top of similar.STOP)
VAGUE = {"need", "needs", "know", "after", "before", "latest", "season", "give", "gives", "going", "still"}

LINKEDIN = re.compile(r"\blinkedin\b", re.IGNORECASE)

HEADER = "Recent articles from the company's news sources. This is not a web search: only these are known.\n"


def _place(profile: dict) -> re.Pattern | None:
    """Names of the company's target countries and their main cities, as they appear in headlines."""
    words = [
        w
        for c in profile["target_countries"]
        for p in [COUNTRIES.get(c, {})]
        for w in [p.get("name", ""), *p.get("cities", []), *p.get("news_names", [])]
        if w
    ]
    return re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b", re.IGNORECASE) if words else None


def _target_first(topic: dict, profile: dict) -> list[dict]:
    """A topic's newest articles from the company's target countries first, then worldwide ones. The target-country
    list reads those countries' feeds and what the news APIs already saved, without asking them: no extra quota.
    Worldwide, articles naming the target market come first, then publisher feeds, then other news API results (an
    API keyword search also returns stories that only mention a word)."""
    place = _place(profile)

    def rank(a: dict) -> tuple[bool, bool]:
        return (not (place and place.search(f"{a['title']} {a.get('summary') or ''}")), a.get("provider") != "rss")

    world = sorted(news.latest(topic["key"], "world", profile)["articles"], key=rank)
    if topic["key"] == "market" or topic.get("worldwide_only") or not profile["target_countries"]:
        return world  # the market topic is the target countries already; a worldwide-only topic has no local version
    return news.latest(topic["key"], "market", profile, ask_apis=False)["articles"] + world


def _by_topic(company_id: int, skip: tuple[str, ...] = ()) -> list[tuple[str, list[dict]]]:
    """(topic key, its newest articles) for every news topic offered to this company, except the skipped ones."""
    profile = market.profile(company_id)
    return [(t["key"], _target_first(t, profile)) for t in news.topics(profile)["topics"] if t["key"] not in skip]


def _line(a: dict) -> str:
    when = (a.get("published_at") or "")[:10] or "date unknown"
    summary = (a.get("summary") or "").strip()
    return f"- {a['title']} ({a['source']}, {when}){': ' + summary[:300] if summary else ''} [{a['url']}]"


def _brief(articles: list[dict]) -> Brief:
    if not articles:
        return Brief("", [])
    return Brief(
        HEADER + "\n".join(_line(a) for a in articles),
        [{"title": a["title"], "url": a["url"], "summary": (a.get("summary") or "")[:300]} for a in articles],
    )


def _unique(articles: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for a in articles:
        if a["url"] not in seen:
            seen.add(a["url"])
            out.append(a)
    return out


def for_post(company_id: int, about: str) -> Brief:
    """Articles that share at least MIN_SHARED_WORDS telling words with the draft and the team's message, best match
    first. Words common across the articles (e.g. "school" on an education feed) don't count. Empty when none match:
    unrelated news would only mislead the AI."""
    pool = _unique([a for _key, topic in _by_topic(company_id) for a in topic])
    words = {id(a): tokens(f"{a['title']} {a.get('summary') or ''}") for a in pool}
    seen_in: dict[str, int] = {}
    for ws in words.values():
        for w in ws:
            seen_in[w] = seen_in.get(w, 0) + 1
    wanted = {w for w in tokens(about) - VAGUE if seen_in.get(w, 0) <= max(1, COMMON_SHARE * len(pool))}
    shared = {id(a): len(wanted & words[id(a)]) for a in pool}
    matched = [a for a in pool if shared[id(a)] >= MIN_SHARED_WORDS]
    matched.sort(key=lambda a: (shared[id(a)], a.get("published_at") or ""), reverse=True)
    return _brief(matched[:NEWS_BRIEF_ARTICLES])


def link_key(url: str) -> str:
    """A link without scheme, "www.", query or trailing slash: the model sometimes copies one slightly differently."""
    return re.sub(r"^https?://(www\.)?", "", url.strip()).split("?")[0].split("#")[0].rstrip("/").lower()


def story_for(text: str, sources: list[dict]) -> dict | None:
    """The story in `sources` (title, url, summary) that `text` (an idea's title and evidence) is about: the one whose
    headline and summary share the most telling words with it, at least STORY_SHARED_WORDS. Words found in many of the
    stories don't count. For an idea that builds on a story but whose model left its sources out."""
    titles = {s["url"]: tokens(f"{s['title']} {s.get('summary') or ''}") for s in sources}
    seen_in: dict[str, int] = {}
    for ws in titles.values():
        for w in ws:
            seen_in[w] = seen_in.get(w, 0) + 1
    wanted = {w for w in tokens(text) - VAGUE if seen_in.get(w, 0) <= max(1, COMMON_SHARE * len(sources))}
    best = max(sources, key=lambda s: len(wanted & titles[s["url"]]), default=None)
    return best if best and len(wanted & titles[best["url"]]) >= STORY_SHARED_WORDS else None


def _in_turn(lists: list[list[dict]], picked: list[dict], limit: int = NEWS_BRIEF_TREND_ARTICLES) -> Brief:
    for i in range(max((len(x) for x in lists), default=0)):
        picked += [x[i] for x in lists if i < len(x)]
    return _brief(_unique(picked)[:limit])


def for_ideas(company_id: int) -> Brief:
    """Current stories for the Content ideas: every topic in turn, target countries first; world headlines left out."""
    return _in_turn([arts for _key, arts in _by_topic(company_id, skip=TREND_SKIP_TOPICS)], [], NEWS_BRIEF_IDEA_ARTICLES)


def for_trends(company_id: int) -> Brief:
    """The newest articles across topics, taken in turn from each topic so every topic is represented. Articles about
    LinkedIn itself (its features, reach and formats) go first: the LinkedIn topic also carries general marketing news,
    which would otherwise crowd them out. World headlines are left out (TREND_SKIP_TOPICS)."""
    by_topic = _by_topic(company_id, skip=TREND_SKIP_TOPICS)
    # Only from the topic's own marketing feeds: news API results that merely mention LinkedIn are often off-topic
    picked = [a for key, arts in by_topic if key == "linkedin" for a in arts if a.get("provider") == "rss" and LINKEDIN.search(a["title"])][
        :TREND_LINKEDIN_ARTICLES
    ]
    return _in_turn([arts for _key, arts in by_topic], picked)
