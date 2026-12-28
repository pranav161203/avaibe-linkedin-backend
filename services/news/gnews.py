"""GNews (https://gnews.io/docs/v4): the free plan gives 100 requests a day of up to 10 articles each, about 12 hours
old, and is for development and testing only. A paid plan is needed to use it on the live site."""

from services.news.base import Article, get, json_body, plain, to_iso

URL = "https://gnews.io/api/v4/search"


def search(api_key: str, query: str, country: str | None, timeout: float, summary_chars: int) -> list[Article]:
    """English articles whose headline or description matches query (GNews's AND / OR syntax), from one country (ISO
    code) or anywhere."""
    params = {"q": query, "lang": "en", "max": 10, "sortby": "publishedAt", "in": "title,description"}
    if country:
        params["country"] = country.lower()
    body = json_body(get(URL, params, timeout, {"X-Api-Key": api_key}))
    return [
        Article(
            title=plain(a.get("title")),
            url=a["url"],
            source=plain((a.get("source") or {}).get("name")) or "GNews",
            published_at=to_iso(a.get("publishedAt")),
            summary=plain(a.get("description"), summary_chars),
            image=a.get("image") if str(a.get("image") or "").startswith("https://") else None,
            provider="gnews",
        )
        for a in body.get("articles") or []
        if isinstance(a, dict) and a.get("title") and str(a.get("url") or "").startswith("http")
    ]
