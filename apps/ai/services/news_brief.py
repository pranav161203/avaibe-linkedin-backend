"""Research from the News page's sources, for AI services that can't search the web (llm.searches_web() is False).

Instead of a web search, the latest articles on the company's news topics (its market and every topic on the News page)
are read through apps.news, with the same rules and budgets as the News page, and given to the model as a dated list
with links. No AI call is spent on it, which matters on free plans with a small daily limit.
"""

from apps.ai.llm import Brief
from apps.analytics.services.similar import tokens
from apps.news import services as news
from apps.workspace.services import market
from common.constants.ai import NEWS_BRIEF_ARTICLES, NEWS_BRIEF_TREND_ARTICLES

MIN_SHARED_WORDS = 2  # an article must share at least this many telling words with the draft
COMMON_SHARE = 0.15  # a word in more than this share of the articles says little about any one of them
# Everyday words that news and drafts share without being about the same thing (on top of similar.STOP)
VAGUE = {"need", "needs", "know", "after", "before", "latest", "season", "give", "gives", "going", "still"}

HEADER = "Recent articles from the company's news sources. This is not a web search: only these are known.\n"


def _by_topic(company_id: int) -> list[list[dict]]:
    """The newest articles of every news topic offered to this company, one list per topic."""
    profile = market.profile(company_id)
    return [news.latest(t["key"], "world", profile)["articles"] for t in news.topics(profile)["topics"]]


def _line(a: dict) -> str:
    when = (a.get("published_at") or "")[:10] or "date unknown"
    summary = (a.get("summary") or "").strip()
    return f"- {a['title']} ({a['source']}, {when}){': ' + summary[:300] if summary else ''} [{a['url']}]"


def _brief(articles: list[dict]) -> Brief:
    if not articles:
        return Brief("", [])
    return Brief(HEADER + "\n".join(_line(a) for a in articles), [{"title": a["title"], "url": a["url"]} for a in articles])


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
    pool = _unique([a for topic in _by_topic(company_id) for a in topic])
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


def for_trends(company_id: int) -> Brief:
    """The newest articles across topics, taken in turn from each topic so every topic is represented."""
    lists = _by_topic(company_id)
    picked: list[dict] = []
    for i in range(max((len(x) for x in lists), default=0)):
        picked += [x[i] for x in lists if i < len(x)]
    return _brief(_unique(picked)[:NEWS_BRIEF_TREND_ARTICLES])
