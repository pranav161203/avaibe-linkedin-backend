"""APITube (https://docs.apitube.io/platform/news-api/): one request costs one point. The free plan allows 10 requests
a minute and 10 articles per request, about 12 hours old; its points per period are shown on APITube's dashboard."""

from services.news.base import Article, NewsSourceError, domain, get, json_body, plain, to_iso

URL = "https://api.apitube.io/v1/news/everything"
MAX_COUNTRIES = 3  # source.country.code takes at most 3


def search(api_key: str, query: str, countries: list[str], timeout: float, summary_chars: int) -> list[Article]:
    """English articles whose headline matches query (APITube's AND / OR / NOT syntax, "phrases" in quotes), from
    publishers in these countries (ISO codes) or anywhere."""
    params = {"query": query, "language.code": "en", "per_page": 10, "sort.by": "published_at", "sort.order": "desc"}
    if countries:
        params["source.country.code"] = ",".join(c.lower() for c in countries[:MAX_COUNTRIES])
    body = json_body(get(URL, params, timeout, {"X-API-Key": api_key}))
    if body.get("status") != "ok":
        raise NewsSourceError(str(body.get("status") or "refused"))
    return [
        Article(
            title=plain(a.get("title")),
            url=a["href"],
            source=domain(a["href"]),
            published_at=to_iso(a.get("published_at")),
            summary=plain(a.get("description"), summary_chars),
            image=a.get("image") if str(a.get("image") or "").startswith("https://") else None,
            provider="apitube",
        )
        for a in body.get("results") or []
        if isinstance(a, dict) and a.get("title") and str(a.get("href") or "").startswith("http")
    ]
