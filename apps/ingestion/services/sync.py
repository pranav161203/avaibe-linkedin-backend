"""Pull a company page's data from LinkedIn's Community Management API into the app's tables.

Works the same against the real API and the local mock (see apps.linkedin_client.community_api.LinkedInAPI).
Runs for a page connected to LinkedIn (apps/linkedin_connect/services/connection.py); dev_tools also runs it against the mock.
Pages without a connection get their data from LinkedIn's export files (apps/ingestion/services/imports/linkedin_export.py).
A post imported from an export earlier is matched (export_twin) and updated, not added again.

What is stored, and why (LinkedIn's data storage rules):
- posts: text, exact publish time, format, link              → Post
- per-post lifetime numbers at the post's current age        → Snapshot (7d / 48h / 24h / 6h / 1h)
- page totals per day, page views, new followers per day     → PageDaily (aggregate reporting data: up to 1 year)
- follower and visitor demographics, as of the sync date     → PageAudience
Not stored: comments, reactions and the people behind them (48-hour / 24-hour limits). Counts come from the stats.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from django.db import transaction
from django.db.models import Max

from apps.brand.services import topics
from apps.linkedin_client.community_api import LinkedInAPI, LinkedInAPIError, enc, rl_list, rl_time
from apps.linkedin_client.standardized import STAFF_LABELS
from apps.workspace.services import market
from common.constants.linkedin import FRESH_DAYS, HISTORY_DAYS, NAMES_MAX_AGE, QUICK_POSTS, VIDEO_REFRESH_EVERY_DAYS
from common.timeutil import as_utc
from core.models import Account, LinkedInName, PageAudience, PageDaily, Post, Snapshot

API_NOTE = "From LinkedIn API"


@dataclass
class SyncResult:
    account: str
    full: bool = True
    calls: int = 0
    posts_created: int = 0
    posts_updated: int = 0
    posts_deleted: int = 0  # gone from LinkedIn since the last sync: marked and hidden in the app
    snapshots: int = 0
    days: int = 0
    demographic_rows: int = 0
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- helpers


def little_to_text(little: str) -> str:
    """LinkedIn 'little' text → plain caption: {hashtag|\\#|tag} → #tag, @[Name](urn) → Name, \\ escapes removed."""
    s = re.sub(r"\{hashtag\|\\?#\|([^}]+)\}", r"#\1", little or "")
    s = re.sub(r"@\[([^\]]+)\]\([^)]*\)", r"\1", s)
    return re.sub(r"\\([\\|{}@\[\]()<>#*_~])", r"\1", s)


def post_format(content: dict | None) -> str:
    """Our format for a post's `content`. "newsletter" (shown as Article) covers link posts and LinkedIn articles and
    newsletter editions, as LinkedIn's own export groups them."""
    if not content:
        return "text"
    if "article" in content:  # a shared link
        return "newsletter"
    if "reference" in content:  # a LinkedIn article / newsletter edition, or a shared event
        return "newsletter" if content["reference"].get("id", "").startswith("urn:li:linkedInArticle:") else "text"
    if "poll" in content:
        return "poll"
    if "multiImage" in content:
        return "image"
    media = (content.get("media") or {}).get("id", "")
    if media.startswith("urn:li:video:"):
        return "video"
    if media.startswith("urn:li:document:"):
        return "carousel"  # LinkedIn's organic "carousel" is a PDF document post
    return "image"


def checkpoint_for_age(hours: float) -> str | None:
    for cp, h in (("7d", 168), ("48h", 48), ("24h", 24), ("6h", 6), ("1h", 1)):
        if hours >= h:
            return cp
    return None


def ms_to_dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def _caption_key(caption: str | None) -> str:
    return re.sub(r"\W+", " ", (caption or "").lower()).strip()[:80]


def export_twin(account: Account, published: datetime, caption: str) -> Post | None:
    """The same post imported earlier from LinkedIn's export, if any. The export links posts by activity id, the API
    by share/ugcPost id, so they are matched by the posting date (the export has no time) and the caption's opening."""
    key = _caption_key(caption)
    if len(key) < 20:
        return None
    near = Post.objects.filter(account=account, time_known=False, published_at__range=(published - timedelta(days=2), published + timedelta(days=2)))
    return next((p for p in near if _caption_key(p.caption) == key), None)


def save_snapshot(post: Post, now: datetime, values: dict) -> bool:
    """Store lifetime numbers at the post's current age. Never overwrites numbers someone typed in."""
    cp = checkpoint_for_age((now - post.published_at).total_seconds() / 3600)
    if not cp:
        return False
    existing = Snapshot.objects.filter(post=post, checkpoint=cp).first()
    if existing and not (existing.notes or "").startswith((API_NOTE, "From LinkedIn export")):
        return False
    Snapshot.objects.update_or_create(post=post, checkpoint=cp, defaults={**values, "captured_at": now, "notes": API_NOTE})
    return True


# ---------------------------------------------------------------- standardized data (names for codes)


class Names:
    """Turns urn:li:geo:… / function / seniority / industry codes into names. Names are kept in LinkedInName: the
    lists are fetched again after NAMES_MAX_AGE, and locations only when a new one appears."""

    PAGE = 100
    LISTS = {
        "functions": "/rest/functions",
        "seniorities": "/rest/seniorities",
        "industries": "/rest/industryTaxonomyVersions/DEFAULT/industries",
    }

    def __init__(self, api: LinkedInAPI, now: datetime):
        self.api = api
        self.now = now
        self.tables: dict[str, dict[str, str]] = {}

    @staticmethod
    def _name(e: dict) -> str:
        return e["name"]["localized"]["en_US"]

    def _table(self, kind: str) -> dict[str, str]:
        if kind not in self.tables:
            newest = LinkedInName.objects.filter(kind=kind).aggregate(m=Max("updated_at"))["m"]
            if kind in self.LISTS and (newest is None or as_utc(newest) < self.now - NAMES_MAX_AGE):
                self._fetch_list(kind)
            self.tables[kind] = dict(LinkedInName.objects.filter(kind=kind).values_list("code", "name"))
        return self.tables[kind]

    def _fetch_list(self, kind: str) -> None:
        """The whole list, page by page (LinkedIn pages these lists without always saying there is more)."""
        found: dict[str, str] = {}
        for start in range(0, 5000, self.PAGE):
            els = self.api.get(self.LISTS[kind], f"start={start}&count={self.PAGE}").get("elements", [])
            found.update({str(e["id"]): self._name(e) for e in els})
            if len(els) < self.PAGE:
                break
        with transaction.atomic():
            LinkedInName.objects.filter(kind=kind).delete()
            LinkedInName.objects.bulk_create([LinkedInName(kind=kind, code=c, name=n[:200]) for c, n in found.items()])

    def _lookup(self, kind: str, urn: str) -> str:
        """A code's name: from the list, else asked for on its own (and kept); the code itself if LinkedIn has none."""
        key = urn.rsplit(":", 1)[-1]
        table = self._table(kind)
        if key not in table:
            try:
                table[key] = self._name(self.api.get(f"{self.LISTS[kind]}/{key}"))
                LinkedInName.objects.update_or_create(kind=kind, code=key, defaults={"name": table[key][:200]})
            except LinkedInAPIError, KeyError:
                table[key] = urn
        return table[key]

    def function(self, urn: str) -> str:
        return self._lookup("functions", urn)

    def seniority(self, urn: str) -> str:
        return self._lookup("seniorities", urn)

    def industry(self, urn: str) -> str:
        return self._lookup("industries", urn)

    def geos(self, urns: list[str]) -> dict[str, str]:
        known = self._table("geo")
        missing = list(dict.fromkeys(u.rsplit(":", 1)[-1] for u in urns if u.rsplit(":", 1)[-1] not in known))
        for i in range(0, len(missing), 50):
            body = self.api.get("/rest/geo", "ids=List(" + ",".join(missing[i : i + 50]) + ")")
            found = {k: v["defaultLocalizedName"]["value"] for k, v in body.get("results", {}).items()}
            LinkedInName.objects.bulk_create([LinkedInName(kind="geo", code=k, name=v[:200]) for k, v in found.items()], ignore_conflicts=True)
            known.update(found)
        return {u: known.get(u.rsplit(":", 1)[-1], u) for u in urns}


# ---------------------------------------------------------------- company page


def _list_posts(api: LinkedInAPI, account: Account, org: str, now: datetime, full: bool) -> list[dict]:
    """Newest first. Quick: the newest QUICK_POSTS (one call). Full: everything, or, once the page's history is
    stored, back to HISTORY_DAYS (older posts don't change and have no numbers)."""
    query = f"q=author&author={enc(org)}&sortBy=CREATED"
    if not full:
        return api.get("/rest/posts", f"{query}&count={QUICK_POSTS}&start=0").get("elements", [])
    cutoff = now - timedelta(days=HISTORY_DAYS)
    have_history = Post.objects.filter(account=account, linkedin_post_id__startswith="urn:li:", published_at__lt=cutoff).exists()
    items: list[dict] = []
    for start in range(0, 100_000, 100):
        els = api.get("/rest/posts", f"{query}&count=100&start={start}").get("elements", [])
        items.extend(els)
        if len(els) < 100 or (have_history and ms_to_dt(els[-1]["publishedAt"]) < cutoff):
            break
    return items


def _mark_deleted(account: Account, items: list[dict], now: datetime) -> int:
    """Mark the page's LinkedIn posts that the listing should have returned but didn't: deleted on LinkedIn.
    The listing is newest first and may stop early (quick sync, stored history), so only posts back to its oldest
    one are checked. Posts younger than an hour are left alone (LinkedIn may not list them yet), and an empty listing
    marks nothing (a LinkedIn hiccup must never hide a whole page)."""
    if not items:
        return 0
    listed = {it["id"] for it in items}
    gone = Post.objects.filter(
        account=account,
        linkedin_post_id__regex=r"^urn:li:(share|ugcPost):",
        deleted_on_linkedin_at__isnull=True,
        published_at__lt=now - timedelta(hours=1),
    ).exclude(linkedin_post_id__in=listed)
    oldest = min(ms_to_dt(it["publishedAt"]) for it in items)
    return gone.filter(published_at__gte=oldest).update(deleted_on_linkedin_at=now)


def sync_company(account: Account, api: LinkedInAPI, now: datetime | None = None, full: bool = True) -> SyncResult:
    """Full: every post's numbers, page totals per day and demographics (once a day is enough: LinkedIn's page data is
    daily). Quick: the newest posts and the numbers of posts younger than FRESH_DAYS, a few calls."""
    now = now or datetime.now(timezone.utc)
    org = account.linkedin_urn
    res = SyncResult(account.name, full=full)
    if not org or not org.startswith("urn:li:organization:"):
        raise ValueError(f"{account.name} has no LinkedIn organization id (urn:li:organization:…)")
    market.use_company(account.company_id)  # topics, segments and local time are the page's company's (run outside a request)

    # 1. Posts
    items = _list_posts(api, account, org, now, full)
    with transaction.atomic():
        for it in items:
            urn = it["id"]
            caption = little_to_text(it.get("commentary", ""))
            fmt = post_format(it.get("content"))
            url = f"https://www.linkedin.com/feed/update/{urn}/"
            published = ms_to_dt(it["publishedAt"])
            post = Post.objects.filter(post_url=url).first()
            if post and post.account_id != account.id:  # stored under another page: never move it across
                res.notes.append(f"{urn} is stored under another page, skipped")
                continue
            post = post or export_twin(account, published, caption)
            fields = {
                "account": account,
                "linkedin_post_id": urn,
                "author": account.name,
                "post_url": url,
                "published_at": published,
                "time_known": True,
                "format": fmt,
                "targeted": bool((it.get("distribution") or {}).get("targetEntities")),
                "caption": caption,
                "hashtags": topics.hashtags(caption),
            }
            if post is None:
                s = topics.suggest(caption)
                Post.objects.create(topic=s["topic"], industry=s["industry"], topic_suggested=bool(s["topic"]), notes=API_NOTE, **fields)
                res.posts_created += 1
            else:
                if post.format != "untagged":  # keep a format the export or the team already gave the post
                    del fields["format"]
                for k, v in fields.items():
                    setattr(post, k, v)
                post.deleted_on_linkedin_at = None  # listed again: back in the app
                post.save()
                res.posts_updated += 1
        res.posts_deleted = _mark_deleted(account, items, now)

    # 2. Lifetime numbers per post: every post of the last 12 months (full), or the fresh ones (quick)
    since = now - timedelta(days=365 if full else FRESH_DAYS)
    targets = {
        p.linkedin_post_id: p
        for p in Post.objects.filter(
            account=account, published_at__gte=since, linkedin_post_id__regex=r"^urn:li:(share|ugcPost):", deleted_on_linkedin_at__isnull=True
        )
    }
    stats: dict[str, dict] = {}
    for key, prefix in (("shares", "urn:li:share:"), ("ugcPosts", "urn:li:ugcPost:")):
        urns = [u for u in targets if u.startswith(prefix)]
        for i in range(0, len(urns), 40):
            body = api.get(
                "/rest/organizationalEntityShareStatistics",
                f"q=organizationalEntity&organizationalEntity={enc(org)}&{key}={rl_list(urns[i : i + 40])}",
            )
            for el in body.get("elements", []):
                stats[el.get("share") or el.get("ugcPost")] = el["totalShareStatistics"]

    # 3. Video views (LinkedIn has them for videos up to ~6 months old): fresh videos every sync; older ones in a full
    # sync on one day of the week each, or when they have none yet
    views: dict[str, int] = {}
    day_number = now.date().toordinal()
    for u, p in targets.items():
        if p.format != "video" or p.published_at < now - timedelta(days=183):
            continue
        due = p.published_at >= now - timedelta(days=FRESH_DAYS) or (
            full and ((p.id + day_number) % VIDEO_REFRESH_EVERY_DAYS == 0 or not Snapshot.objects.filter(post=p, video_views__isnull=False).exists())
        )
        if due:
            els = api.get("/rest/videoAnalytics", f"q=entity&entity={enc(u)}&type=VIDEO_VIEW&aggregation=ALL").get("elements", [])
            if els:
                views[u] = els[0]["value"]

    with transaction.atomic():
        for u, p in targets.items():
            s = stats.get(u, {})  # posts with no activity are left out by LinkedIn: count as 0
            values = {
                "impressions": s.get("impressionCount", 0),
                "clicks": s.get("clickCount", 0),
                "reactions": s.get("likeCount", 0),
                "comments": s.get("commentCount", 0),
                "reposts": s.get("shareCount", 0),
            }
            if u in views:
                values["video_views"] = views[u]
            if save_snapshot(p, now, values):
                res.snapshots += 1

    if not full:
        res.calls = api.calls
        return res

    # 4. Page totals per day: content, page views, new followers (last 12 months; followers up to 2 days ago)
    start_ms = int((now - timedelta(days=365)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    end_ms = int(now.timestamp() * 1000)
    days: dict[date, dict] = {}

    def day(ms):
        return days.setdefault(ms_to_dt(ms).date(), {})

    body = api.get(
        "/rest/organizationalEntityShareStatistics",
        f"q=organizationalEntity&organizationalEntity={enc(org)}&timeIntervals={rl_time(start_ms, end_ms)}",
    )
    for el in body.get("elements", []):
        s = el["totalShareStatistics"]
        day(el["timeRange"]["start"]).update(
            impressions=s.get("impressionCount"),
            unique_impressions=s.get("uniqueImpressionsCount", s.get("uniqueImpressionsCounts")),
            clicks=s.get("clickCount"),
            reactions=s.get("likeCount"),
            comments=s.get("commentCount"),
            reposts=s.get("shareCount"),
        )
    body = api.get("/rest/organizationPageStatistics", f"q=organization&organization={enc(org)}&timeIntervals={rl_time(start_ms, end_ms)}")
    for el in body.get("elements", []):
        v = el["totalPageStatistics"]["views"].get("allPageViews", {})
        day(el["timeRange"]["start"]).update(page_views=v.get("pageViews"), unique_visitors=v.get("uniquePageViews"))
    body = api.get(
        "/rest/organizationalEntityFollowerStatistics",
        f"q=organizationalEntity&organizationalEntity={enc(org)}&timeIntervals={rl_time(start_ms, end_ms)}",
    )
    for el in body.get("elements", []):
        g = el["followerGains"]
        day(el["timeRange"]["start"])["new_followers"] = (g.get("organicFollowerGain") or 0) + (g.get("paidFollowerGain") or 0)
    with transaction.atomic():
        for d, vals in days.items():
            PageDaily.objects.update_or_create(account=account, date=d, defaults=vals)
    res.days = len(days)

    # 5. Followers and visitors by country (exact), place (top 100), job function, seniority, industry, company size (as of today)
    names = Names(api, now)
    total = api.get(f"/rest/networkSizes/{enc(org)}", "edgeType=COMPANY_FOLLOWED_BY_MEMBER")["firstDegreeSize"]
    fol = api.get("/rest/organizationalEntityFollowerStatistics", f"q=organizationalEntity&organizationalEntity={enc(org)}")["elements"][0]
    vis = api.get("/rest/organizationPageStatistics", f"q=organization&organization={enc(org)}")["elements"][0]
    geo = names.geos(
        [
            e["geo"]
            for e in fol.get("followerCountsByGeo", [])
            + vis.get("pageStatisticsByGeo", [])
            + fol.get("followerCountsByGeoCountry", [])
            + vis.get("pageStatisticsByGeoCountry", [])
        ]
    )

    def fcount(e):
        return e["followerCounts"]["organicFollowerCount"]  # LinkedIn puts organic + paid in this field

    def vcount(e):
        return e["pageStatistics"]["views"]["allPageViews"]["pageViews"]

    follower_rows = (
        [("country", geo[e["geo"]], fcount(e)) for e in fol.get("followerCountsByGeoCountry", [])]
        + [("location", geo[e["geo"]], fcount(e)) for e in fol.get("followerCountsByGeo", [])]
        + [("job_function", names.function(e["function"]), fcount(e)) for e in fol.get("followerCountsByFunction", [])]
        + [("seniority", names.seniority(e["seniority"]), fcount(e)) for e in fol.get("followerCountsBySeniority", [])]
        + [("industry", names.industry(e["industry"]), fcount(e)) for e in fol.get("followerCountsByIndustry", [])]
        + [
            ("company_size", STAFF_LABELS.get(e["staffCountRange"], e["staffCountRange"]), fcount(e))
            for e in fol.get("followerCountsByStaffCountRange", [])
        ]
    )
    visitor_rows = (
        [("country", geo[e["geo"]], vcount(e)) for e in vis.get("pageStatisticsByGeoCountry", [])]
        + [("location", geo[e["geo"]], vcount(e)) for e in vis.get("pageStatisticsByGeo", [])]
        + [("job_function", names.function(e["function"]), vcount(e)) for e in vis.get("pageStatisticsByFunction", [])]
        + [("seniority", names.seniority(e["seniority"]), vcount(e)) for e in vis.get("pageStatisticsBySeniority", [])]
        + [("industry", names.industry(e["industryV2"]), vcount(e)) for e in vis.get("pageStatisticsByIndustryV2", [])]
        + [
            ("company_size", STAFF_LABELS.get(e["staffCountRange"], e["staffCountRange"]), vcount(e))
            for e in vis.get("pageStatisticsByStaffCountRange", [])
        ]
    )
    visitor_total = vis["totalPageStatistics"]["views"]["allPageViews"]["pageViews"]
    as_of = now.date()
    with transaction.atomic():
        for audience, rows, tot in (("followers", follower_rows, total), ("visitors", visitor_rows, visitor_total)):
            PageAudience.objects.filter(account=account, as_of=as_of, audience=audience).delete()
            merged: dict[tuple[str, str], int] = {}
            for dim, value, n in rows:
                merged[(dim, value[:200])] = merged.get((dim, value[:200]), 0) + n
            PageAudience.objects.bulk_create(
                [
                    PageAudience(account=account, as_of=as_of, audience=audience, total=tot, dimension=d, value=v, count=n)
                    for (d, v), n in merged.items()
                ]
            )
            res.demographic_rows += len(merged)

    res.calls = api.calls
    return res
