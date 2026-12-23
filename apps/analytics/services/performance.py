"""Analytics over stored posts and snapshots.

Principles (from docs/product-brief.md):
- Compare posts at the SAME checkpoint (e.g. all at 24h), never mixed ages.
- Use medians, not averages.
- Classify against the page's own history, per format where there is enough data.
- Never crown a time slot on fewer than min_slot_posts() posts.
- All thresholds are editable on the Settings page (settings_store).
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property
from statistics import median
from typing import Any

from django.db.models import Prefetch

from apps.analytics.services.metrics import click_rate, engagement_rate, engagements, post_shares, post_summary
from apps.workspace.services import settings_store
from common.constants.posts import CHECKPOINT_HOURS
from common.timeutil import as_utc, now_utc, to_local
from core.models import Post, PostAudience, Snapshot


# Thresholds are editable on the Settings page (settings_store "performance")
def min_history() -> int:
    return settings_store.get("performance")["min_history"]


def min_slot_posts() -> int:
    return settings_store.get("performance")["min_slot_posts"]


def labels() -> list[tuple[float, str]]:
    p = settings_store.get("performance")
    return [
        (p["cut_high"], "High performer"),
        (p["cut_above"], "Above average"),
        (p["cut_average"], "Average"),
        (p["cut_below"], "Below average"),
        (0.0, "Needs investigation"),
    ]


METRICS: dict[str, Callable[[Snapshot], float | None]] = {
    "impressions": lambda s: s.impressions,
    "members_reached": lambda s: s.members_reached,
    "engagements": engagements,
    "engagement_rate": engagement_rate,
    "click_rate": click_rate,
    "clicks": lambda s: s.clicks,
    "reactions": lambda s: s.reactions,
    "comments": lambda s: s.comments,
    "reposts": lambda s: s.reposts,
    "video_views": lambda s: s.video_views,
    "poll_votes": lambda s: s.poll_votes,
    "newsletter_views": lambda s: s.newsletter_views,
    "newsletter_subscribers": lambda s: s.newsletter_subscribers,
    "followers_gained": lambda s: s.followers_gained,
}

# The metric each format is judged on for best-time analysis (assignment brief)
FORMAT_TIME_METRIC = {
    "image": "impressions",
    "carousel": "engagement_rate",
    "video": "video_views",
    "poll": "poll_votes",
    "newsletter": "newsletter_views",
    "text": "comments",
    "untagged": "impressions",
}

INSUFFICIENT = "Insufficient history"


def _times(share_key: str) -> Callable[[Snapshot, dict[str, float | None]], float | None]:
    def f(s: Snapshot, shares: dict[str, float | None]) -> float | None:
        sh = shares[share_key]
        return None if sh is None or s.impressions is None else s.impressions * sh

    return f


# Relevant-reach metrics: need the post's audience breakdown. Estimates are
# impressions x audience share, and the share is a lower bound (LinkedIn lists top values only).
AUDIENCE_METRICS: dict[str, Callable[[Snapshot, dict[str, float | None]], float | None]] = {
    "target_impressions": _times("target_share"),
    "industry_impressions": _times("industry_share"),
    "decision_maker_impressions": _times("decision_maker_share"),
    "target_share": lambda s, sh: sh["target_share"],
    "industry_share": lambda s, sh: sh["industry_share"],
    "decision_maker_share": lambda s, sh: sh["decision_maker_share"],
}
ALL_METRICS = set(METRICS) | set(AUDIENCE_METRICS)


@dataclass
class Row:
    post: Post
    snap: Snapshot
    published: datetime  # aware UTC

    @property
    def local(self) -> datetime:
        return to_local(self.published)

    @cached_property
    def shares(self) -> dict[str, float | None]:
        return post_shares(self.post)

    @property
    def has_audience(self) -> bool:
        return bool(self.post.audience)

    def value(self, metric: str) -> float | None:
        if metric in AUDIENCE_METRICS:
            return AUDIENCE_METRICS[metric](self.snap, self.shares)
        return METRICS[metric](self.snap)


def _pick(snaps: list[Snapshot], checkpoint: str) -> Snapshot | None:
    if checkpoint == "latest":
        return max(snaps, key=lambda s: CHECKPOINT_HOURS[s.checkpoint], default=None)
    return next((s for s in snaps if s.checkpoint == checkpoint), None)


def posts_queryset():
    """Posts with their snapshots and audience rows loaded as plain lists
    (post.snapshots / post.audience), which the analysis code below relies on. Posts deleted on LinkedIn are left out."""
    return Post.objects.filter(deleted_on_linkedin_at__isnull=True).prefetch_related(
        Prefetch("snapshot_items", queryset=Snapshot.objects.order_by("id"), to_attr="snapshots"),
        Prefetch("audience_items", queryset=PostAudience.objects.order_by("id"), to_attr="audience"),
    )


def load_posts(account_id: int) -> list[Post]:
    return list(posts_queryset().filter(account_id=account_id).order_by("-published_at"))


def in_range(posts: list, days: int | None = None, start: date | None = None, end: date | None = None) -> list:
    """Posts published in the last `days` days, and/or between the local dates start and end (inclusive)."""
    if days is not None:
        since = now_utc() - timedelta(days=days)
        posts = [p for p in posts if p.published_at >= since]
    if start:
        posts = [p for p in posts if to_local(p.published_at).date() >= start]
    if end:
        posts = [p for p in posts if to_local(p.published_at).date() <= end]
    return posts


def main_checkpoint(posts: list[Post]) -> str:
    """The checkpoint most posts have a snapshot for, so a first view shows as much data as possible.
    Manually tracked accounts usually land on 24h; history imported from a LinkedIn export lands on
    7d (its totals are stored as 7-day figures). Ties go to the earlier checkpoint."""
    counts = {cp: 0 for cp in CHECKPOINT_HOURS}
    for p in posts:
        for s in p.snapshots:
            counts[s.checkpoint] += 1
    if not any(counts.values()):
        return "24h"
    best = max(counts.values())
    if counts["24h"] == best:
        return "24h"
    return next(cp for cp in CHECKPOINT_HOURS if counts[cp] == best)


def build_rows(
    posts: list[Post],
    checkpoint: str,
    fmt: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[Row]:
    rows = []
    for p in posts:
        if fmt and p.format != fmt:
            continue
        pub = as_utc(p.published_at)
        if since and pub < since:
            continue
        if until and pub >= until:
            continue
        snap = _pick(p.snapshots, checkpoint)
        if snap:
            rows.append(Row(p, snap, pub))
    return rows


def median_of(values: list[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return median(vals) if vals else None


def total_of(values: list[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return sum(vals) if vals else None


# ---------------------------------------------------------------- classification


def _pct_rank(value: float, values: list[float]) -> float:
    if len(values) < 2:
        return 0.5
    less = sum(1 for v in values if v < value)
    equal = sum(1 for v in values if v == value)
    return (less + 0.5 * (equal - 1)) / (len(values) - 1)


def classify(rows: list[Row], metric: str) -> dict[int, dict[str, Any]]:
    """Label each post against the account's own history at the same checkpoint.
    Baseline = same-format posts if there are enough of them, else all posts."""
    by_format: dict[str, list[float]] = defaultdict(list)
    all_vals: list[float] = []
    for r in rows:
        v = r.value(metric)
        if v is not None:
            by_format[r.post.format].append(v)
            all_vals.append(v)

    need = min_history()
    cutoffs = labels()
    result: dict[int, dict[str, Any]] = {}
    for r in rows:
        v = r.value(metric)
        if v is None:
            result[r.post.id] = {"label": INSUFFICIENT, "baseline": "metric not recorded"}
            continue
        same = by_format[r.post.format]
        if len(same) >= need:
            base, desc = same, f"{len(same)} {r.post.format} posts"
        elif len(all_vals) >= need:
            base, desc = all_vals, f"all {len(all_vals)} posts"
        else:
            result[r.post.id] = {
                "label": INSUFFICIENT,
                "baseline": f"{len(all_vals)} posts (need {need})",
            }
            continue
        pct = _pct_rank(v, base)
        label = next(lbl for cut, lbl in cutoffs if pct >= cut)
        result[r.post.id] = {"label": label, "baseline": desc, "percentile": round(pct, 3)}
    return result


def row_out(r: Row, metric: str, labels: dict[int, dict[str, Any]]) -> dict[str, Any]:
    s = r.snap
    return {
        "post": post_summary(r.post),
        "checkpoint": s.checkpoint,
        "value": r.value(metric),
        "impressions": s.impressions,
        "engagements": engagements(s),
        "engagement_rate": engagement_rate(s),
        "clicks": s.clicks,
        "comments": s.comments,
        "classification": labels.get(r.post.id),
    }
