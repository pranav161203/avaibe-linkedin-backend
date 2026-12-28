"""NewsData.io (https://newsdata.io/documentation): one request is one credit and returns up to 10 articles. The free
plan has 200 credits a day and 30 per 15 minutes, and its articles are about 12 hours old."""

from services.news.base import Article, NewsSourceError, QuotaError, get, json_body, plain, to_iso

URL = "https://newsdata.io/api/1/latest"


def search(api_key: str, query: str, countries: list[str], timeout: float, summary_chars: int) -> list[Article]:
    """English articles whose headline matches query (NewsData's AND / OR syntax), from these countries (ISO codes) or
    anywhere. Headline only: matching the whole text brings in stories that mention a keyword in passing."""
    params = {"qInTitle": query, "language": "en", "removeduplicate": 1}
    if countries:
        params["country"] = ",".join(c.lower() for c in countries)
    body = json_body(get(URL, params, timeout, {"X-ACCESS-KEY": api_key}))
    if body.get("status") != "success":
        code = str((body.get("results") or {}).get("code", "")) if isinstance(body.get("results"), dict) else ""
        if "RateLimit" in code or "Quota" in code:
            raise QuotaError("limit reached")
        raise NewsSourceError(code or "refused")
    return [
        Article(
            title=plain(a.get("title")),
            url=a["link"],
            source=plain(a.get("source_name") or a.get("source_id")) or "NewsData.io",
            published_at=to_iso(f"{a['pubDate']}+00:00" if a.get("pubDate") else None),
            summary=plain(a.get("description"), summary_chars),
            image=a.get("image_url") if str(a.get("image_url") or "").startswith("https://") else None,
            provider="newsdata",
        )
        for a in body.get("results") or []
        if isinstance(a, dict) and a.get("title") and str(a.get("link") or "").startswith("http")
    ]
