"""The News page: its topics, what each one searches for, and the limits that keep the free news plans within quota.

Each topic has
- "keywords": searched for in the news APIs (the first few, joined with OR) and matched in RSS feeds that cover more
  than one subject (a country's business news, for example). Short words are matched as whole words.
- "feeds": RSS feeds of worldwide publications that are about the topic, so every item counts. A country's own
  business and technology feeds are in its preset in markets.py ("news_feeds").
- "feeds_only": the topic reads only its feeds, worldwide (no news API search, no market version).

"market" is the company's own target market: its countries' business and technology feeds (every item) and the news
APIs filtered to those countries, about its target industries (Settings -> Market). Other topics, for a market, keep
only the items of those feeds that are about the topic.
"""

NEWS_TOPICS: dict[str, dict] = {
    "market": {
        "label": "Your market",
        "keywords": ["business", "technology", "startup", "investment", "digital"],
        "feeds": [],
    },
    # Headlines from around the world, from the publishers' feeds only (too broad for a keyword search)
    "world": {
        "label": "World news",
        "keywords": [],
        "feeds": [
            "https://feeds.bbci.co.uk/news/world/rss.xml",
            "https://www.aljazeera.com/xml/rss/all.xml",
            "https://www.theguardian.com/world/rss",
        ],
        "feeds_only": True,
    },
    "software": {
        "label": "Software and apps",
        "keywords": ["software development", "app development", "developers", "software", "mobile app", "web app"],
        "feeds": ["https://stackoverflow.blog/feed/", "https://github.blog/feed/", "https://www.infoq.com/feed"],
    },
    "ai": {
        "label": "AI and automation",
        "keywords": ["artificial intelligence", "generative AI", "machine learning", "automation", "AI", "LLM"],
        "feeds": ["https://www.technologyreview.com/topic/artificial-intelligence/feed"],
    },
    "edtech": {
        "label": "EdTech",
        "keywords": ["edtech", "education technology", "e-learning", "learning management system", "school", "education"],
        "feeds": ["https://www.edsurge.com/articles_rss"],
    },
    "startups": {
        "label": "Startups and funding",
        "keywords": ["startup", "funding round", "venture capital", "seed round", "Series A", "investment"],
        "feeds": ["https://techcrunch.com/category/startups/feed/"],
    },
    "transformation": {
        "label": "Digital transformation",
        "keywords": ["digital transformation", "cloud", "enterprise software", "modernisation", "digital government", "digital"],
        "feeds": ["https://www.cio.com/feed/", "https://www.zdnet.com/topic/digital-transformation/rss.xml"],
    },
    "design": {
        "label": "UX and design",
        "keywords": ["UX design", "user experience", "UI design", "product design", "UX", "UI"],
        "feeds": ["https://www.smashingmagazine.com/feed/", "https://uxdesign.cc/feed"],
    },
    "security": {
        "label": "Cybersecurity",
        "keywords": ["cybersecurity", "data breach", "data privacy", "ransomware", "cyber attack", "security"],
        "feeds": ["https://feeds.feedburner.com/TheHackersNews", "https://krebsonsecurity.com/feed/"],
    },
    "linkedin": {
        "label": "LinkedIn and social media",
        "keywords": ["LinkedIn", "social media marketing", "B2B marketing", "content marketing", "algorithm", "social media"],
        # A news API search for "LinkedIn" mostly returns stories that only mention it (dating, job hunts, its puzzle
        # game): an API story is kept only when its headline is about marketing on the platform. Regex alternatives.
        "api_title_words": (
            "marketing|marketers?|algorithm|features?|creators?|B2B|brands?|ads|advertising|engagement|reach|newsletters?"
            "|launch(es)?|video|company pages?|content|posts?|social media|followers"
        ),
        "feeds": [
            "https://www.socialmediatoday.com/feeds/topic/linkedin/",  # LinkedIn's own feature, reach and format changes
            "https://www.socialmediatoday.com/feeds/news/",
            "https://www.socialmediaexaminer.com/feed/",
            "https://www.marketingdive.com/feeds/news/",
        ],
    },
    "careers": {
        "label": "Tech careers and hiring",
        "keywords": ["tech jobs", "hiring", "layoffs", "talent", "remote work", "workforce"],
        "feeds": ["https://www.hrdive.com/feeds/news/"],
    },
}

NEWS_SCOPES = ("world", "market")  # worldwide, or only the company's target countries

# Every news source and its rules. Each plan has its own limits (some allow hundreds of requests a day, some one), so
# each source says how it is used:
# - mode "live": asked when someone opens the topic, the answer kept in memory for refresh_minutes. Only for sources
#   with no plan limits (the RSS feeds).
# - mode "stored": the answer is saved in the database (core.models.NewsArticle) and shown to every company that asks
#   for the same topic and countries. It is asked again only when the saved list is older than refresh_minutes AND
#   every budget has room, so even a source that allows 1 request a day keeps showing its last articles.
# Budgets are our own ceilings, a little under the plan's, counted from the request log (core.models.NewsFetch):
#   per_day (since 00:00 UTC), per_30_days (rolling), per_window ((requests, minutes): the plan's short-term limit).
# pause_seconds: how long the source rests after it answers "limit reached".
# topics: optional; only these topics ask this source (for a plan too small to cover every topic).
# Adding a source: its client in services/news/, its key in common.conf.news_keys, a row here, a branch in
# apps.news.services._api_call.
NEWS_SOURCES: dict[str, dict] = {
    "rss": {"label": "Publisher feeds", "mode": "live", "refresh_minutes": 60},
    # Free plan: 200 credits a day, 30 per 15 minutes; one credit per request of up to 10 articles, 12 hours old
    "newsdata": {
        "label": "NewsData.io",
        "mode": "stored",
        "refresh_minutes": 6 * 60,
        "per_day": 180,
        "per_window": (25, 15),
        "pause_seconds": 15 * 60,
    },
    # Free plan: 100 requests a day, about 1 a second, 12 hours old; for development and testing only
    "gnews": {"label": "GNews", "mode": "stored", "refresh_minutes": 12 * 60, "per_day": 90, "pause_seconds": 60},
    # Free plan: commercial use allowed with credit and a link to the source
    "currents": {"label": "Currents", "mode": "stored", "refresh_minutes": 6 * 60, "per_day": 500, "pause_seconds": 5 * 60},
    # Free plan: 100 points (one per request), 10 requests a minute, 12 hours old. The docs don't say how often the
    # points renew, so it is used sparingly: a list is kept a day, and at most 3 requests a day.
    "apitube": {
        "label": "APITube",
        "mode": "stored",
        "refresh_minutes": 24 * 60,
        "per_day": 3,
        "per_30_days": 90,
        "per_window": (8, 1),
        "pause_seconds": 60,
    },
}
NEWS_FAILED_RETRY_MINUTES = 30  # a stored source whose last request failed is tried again after this, not sooner

NEWS_MAX_ARTICLES = 60
NEWS_API_RESERVED = 15  # of those, places kept for news API results when the publisher feeds could fill them all
# Headlines that are never business news (games and horoscopes): left out of every topic. Regex words.
NEWS_NOISE_WORDS = ("puzzles?", "crosswords?", "wordle", "pinpoint", "horoscopes?")
NEWS_MAX_AGE_DAYS = 30  # older articles are left out, and deleted from the database
NEWS_FETCH_LOG_DAYS = 31  # the request log must cover the longest budget (per_30_days)
NEWS_SOURCE_TIMEOUT = 10.0  # seconds for one source; a slow source is left out, the others still show
NEWS_SUMMARY_CHARS = 300
NEWS_API_KEYWORDS = 4  # how many of a topic's keywords go into one news API search
NEWS_MAX_COUNTRIES = 5  # the news APIs take at most this many countries in one search
