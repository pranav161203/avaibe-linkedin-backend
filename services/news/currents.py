"""Currents API (https://currentsapi.services/en/docs/): its free plan allows commercial use as long as each article
is credited and linked to its source, which the News page always does."""

from services.news.base import Article, NewsSourceError, domain, get, json_body, plain, to_iso

URL = "https://api.currentsapi.services/v1/search"


def search(api_key: str, keywords: str, country: str | None, timeout: float, summary_chars: int) -> list[Article]:
    """English articles about keywords, from one country (ISO code) or anywhere."""
    params = {"keywords": keywords, "language": "en"}
    if country:
        params["country"] = country.upper()
    body = json_body(get(URL, params, timeout, {"Authorization": api_key}))
    if str(body.get("status", "")).lower() != "ok":
        raise NewsSourceError(str(body.get("msg") or "refused"))
    return [
        Article(
            title=plain(a.get("title")),
            url=a["url"],
            source=domain(a["url"]),
            published_at=to_iso(a.get("published")),
            summary=plain(a.get("description"), summary_chars),
            image=a.get("image") if str(a.get("image") or "").startswith("https://") else None,
            provider="currents",
        )
        for a in body.get("news") or []
        if isinstance(a, dict) and a.get("title") and str(a.get("url") or "").startswith("http")
    ]
