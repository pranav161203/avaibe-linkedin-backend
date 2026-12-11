"""Numbers derived from stored rows (engagements, rates, audience shares) and the post summary every analytics
result carries. Used by the analytics and AI services and by apps/content/serializers.py."""

from typing import Any

from apps.analytics.services import segments
from common.timeutil import as_utc, slot_label, to_local
from core.models import PageAudience, Post, Snapshot


def engagements(s: Snapshot) -> int | None:
    """Reactions + comments + reposts + clicks. None if none were recorded."""
    parts = [s.reactions, s.comments, s.reposts, s.clicks]
    if all(p is None for p in parts):
        return None
    return sum(p or 0 for p in parts)


def engagement_rate(s: Snapshot) -> float | None:
    e = engagements(s)
    if e is None or not s.impressions:
        return None
    return e / s.impressions


def click_rate(s: Snapshot) -> float | None:
    if s.clicks is None or not s.impressions:
        return None
    return s.clicks / s.impressions


def post_summary(p: Post) -> dict[str, Any]:
    local = to_local(p.published_at)
    return {
        "id": p.id,
        "ref": p.ref,
        "account_id": p.account_id,
        "post_url": p.post_url,
        "linkedin_post_id": p.linkedin_post_id,
        "author": p.author,
        "published_at": as_utc(p.published_at).isoformat(),
        "published_at_local": local.strftime("%Y-%m-%d %H:%M"),
        "day_local": local.strftime("%A"),
        "slot_local": slot_label(local) if p.time_known else None,
        "time_known": p.time_known,
        "targeted": p.targeted,
        "format": p.format,
        "topic": p.topic,
        "topic_suggested": p.topic_suggested,
        "goal": p.goal,
        "industry": p.industry,
        "keywords": p.keywords or [],
        "cta": p.cta,
        "hashtags": p.hashtags or [],
        "caption": p.caption,
        "notes": p.notes,
    }


def audience_tuples(p: Post) -> list[tuple[str, str, float]]:
    return [(a.dimension, a.value, a.pct / 100) for a in p.audience]


def post_shares(p: Post) -> dict[str, float | None]:
    return segments.all_shares(audience_tuples(p))


def page_audience_shares(rows: list[PageAudience]) -> dict[str, float | None]:
    """Shares for one page snapshot. Uses count/total when both exist, else pct."""
    tuples = []
    for r in rows:
        if r.count is not None and r.total:
            share = r.count / r.total
        elif r.pct is not None:
            share = r.pct / 100
        else:
            continue
        tuples.append((r.dimension, r.value, share))
    return segments.all_shares(tuples)
