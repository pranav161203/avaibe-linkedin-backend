"""Publishers' RSS 2.0 and Atom feeds: free, no key. Only the headline, link, date, a short summary and the picture are
kept; the article itself stays on the publisher's site."""

import xml.etree.ElementTree as ET

from services.news.base import Article, NewsSourceError, get, plain, to_iso

ATOM = "{http://www.w3.org/2005/Atom}"
MEDIA = "{http://search.yahoo.com/mrss/}"
DC = "{http://purl.org/dc/elements/1.1/}"


def fetch(url: str, timeout: float, summary_chars: int) -> list[Article]:
    """The feed's items, newest first as the feed lists them. NewsSourceError if it can't be read."""
    try:
        root = ET.fromstring(get(url, None, timeout).content)
    except ET.ParseError as e:
        raise NewsSourceError("not a feed") from e
    channel = root.find("channel")
    if channel is not None:
        source = publisher(channel.findtext("title")) or url
        return [a for item in channel.iter("item") if (a := _rss_item(item, source, summary_chars))]
    if root.tag == f"{ATOM}feed":
        source = publisher(root.findtext(f"{ATOM}title")) or url
        return [a for entry in root.iter(f"{ATOM}entry") if (a := _atom_entry(entry, source, summary_chars))]
    raise NewsSourceError("not a feed")


def publisher(feed_title: str | None) -> str:
    """The publisher's name from a feed title: "World news | The Guardian" -> "The Guardian" (the name follows a bar),
    "Al Jazeera – Breaking News, World News..." -> "Al Jazeera" (it comes before a dash)."""
    title = plain(feed_title)
    if " | " in title:
        return title.rsplit(" | ", 1)[1].strip()
    for dash in (" – ", " — ", " - "):
        if dash in title:
            return title.split(dash, 1)[0].strip()
    return title


def _rss_item(item: ET.Element, source: str, summary_chars: int) -> Article | None:
    title, link = plain(item.findtext("title")), (item.findtext("link") or "").strip()
    if not title or not link.startswith("http"):
        return None
    return Article(
        title=title,
        url=link,
        source=plain(item.findtext("source")) or source,
        published_at=to_iso(item.findtext("pubDate") or item.findtext(f"{DC}date")),
        summary=plain(item.findtext("description"), summary_chars),
        image=_image(item),
        provider="rss",
    )


def _atom_entry(entry: ET.Element, source: str, summary_chars: int) -> Article | None:
    links = entry.findall(f"{ATOM}link")
    link = next((x.get("href") for x in links if x.get("rel", "alternate") == "alternate"), None) or ""
    title = plain(entry.findtext(f"{ATOM}title"))
    if not title or not link.startswith("http"):
        return None
    return Article(
        title=title,
        url=link,
        source=source,
        published_at=to_iso(entry.findtext(f"{ATOM}published") or entry.findtext(f"{ATOM}updated")),
        summary=plain(entry.findtext(f"{ATOM}summary") or entry.findtext(f"{ATOM}content"), summary_chars),
        image=_image(entry),
        provider="rss",
    )


def _image(item: ET.Element) -> str | None:
    """The item's picture: media:content or media:thumbnail, else an image enclosure."""
    for tag in (f"{MEDIA}content", f"{MEDIA}thumbnail"):
        for el in item.iter(tag):
            url = el.get("url", "")
            if url.startswith("https://") and el.get("medium", "image") == "image":
                return url
    enclosure = item.find("enclosure")
    if enclosure is not None and enclosure.get("type", "").startswith("image/") and enclosure.get("url", "").startswith("https://"):
        return enclosure.get("url")
    return None
