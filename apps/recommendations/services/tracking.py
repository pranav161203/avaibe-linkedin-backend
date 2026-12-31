"""The lasting record of suggestions the team implemented or chose not to, and whether implemented ones worked.

When a suggestion is marked Implemented or Not implemented, a SuggestionRecord keeps its title and the page's numbers
for the MEASURE_DAYS before. The numbers after are worked out when read, over the MEASURE_DAYS from the decision (or
up to today while that window is still running). The team then marks the result: worked, no change, didn't work.
The numbers show what changed on the page in that time, not that the suggestion caused it; the team's verdict says.

A decision round: while the team's decision on a key (SuggestionDecision) is Implemented or Not implemented, the
latest record for that key is the current one and a new decision updates it. Once that decision is gone (undone, or
removed by suggestion_decisions.tidy so the suggestion can come back), the next decision starts a new record.
"""

from datetime import datetime, timedelta
from typing import Any

from django.db.models import Sum

from apps.analytics.services.metrics import engagement_rate
from apps.analytics.services.performance import build_rows, load_posts, main_checkpoint, median_of
from common.constants.suggestions import MEASURE_DAYS, TRACKED_STATUSES
from common.timeutil import as_utc, now_utc
from core.models import PageDaily, SuggestionRecord

WINDOW = timedelta(days=MEASURE_DAYS)


def page_numbers(account_id: int, start: datetime, end: datetime, checkpoint: str | None = None) -> dict[str, Any]:
    """The page's numbers between start and end: posts published, their median impressions and engagement rate (at
    the checkpoint most posts have), and new followers and page views from LinkedIn's daily page data."""
    posts = load_posts(account_id)
    cp = checkpoint or main_checkpoint(posts)
    rows = build_rows(posts, cp, since=start, until=end)
    published = sum(1 for p in posts if start <= as_utc(p.published_at) < end)
    daily = PageDaily.objects.filter(account_id=account_id, date__gte=start.date(), date__lt=end.date())
    sums = daily.aggregate(new_followers=Sum("new_followers"), page_views=Sum("page_views"))
    return {
        "checkpoint": cp,
        "posts": published,
        "median_impressions": median_of([r.snap.impressions for r in rows]),
        "median_engagement_rate": median_of([engagement_rate(r.snap) for r in rows]),
        "new_followers": sums["new_followers"],
        "page_views": sums["page_views"],
    }


def record_decision(
    account_id: int, key: str, previous: str | None, status: str | None, user_id: int | None, title: str, area: str, how: str = ""
) -> None:
    """Keep the record in step with a decision (`previous`: the decision's status before this one). Implemented / Not
    implemented create or update this round's record; Later and Undo make the suggestion pending again, so this
    round's record goes. `how`: what the app saw, when it moved the suggestion by itself (detect.py)."""
    rec = None
    if previous in TRACKED_STATUSES:
        rec = SuggestionRecord.objects.filter(account_id=account_id, key=key).order_by("-decided_at").first()
    if status not in TRACKED_STATUSES:
        if rec:
            rec.delete()
        return
    now = now_utc()
    if rec is None:
        rec = SuggestionRecord(account_id=account_id, key=key)
    if rec.status != status:
        rec.decided_at = now
        rec.decided_by_id = user_id
        rec.verdict = rec.verdict_by_id = rec.verdict_at = None
        rec.note = ""
    rec.status = status
    rec.how = how[:200]
    rec.title = (title or rec.title or key)[:300]
    rec.area = (area or rec.area)[:30]
    if status == "implemented" and not rec.before:
        rec.before = page_numbers(account_id, now - WINDOW, now)
    rec.save()


def record_out(rec: SuggestionRecord, now: datetime | None = None) -> dict[str, Any]:
    now = now or now_utc()
    decided = as_utc(rec.decided_at)
    out: dict[str, Any] = {
        "id": rec.id,
        "key": rec.key,
        "title": rec.title,
        "area": rec.area,
        "status": rec.status,
        "decided_at": decided.isoformat(),
        "decided_by": rec.decided_by.email if rec.decided_by_id else None,
        "how": rec.how,
        "verdict": rec.verdict,
        "note": rec.note,
        "verdict_at": as_utc(rec.verdict_at).isoformat() if rec.verdict_at else None,
        "before": None,
        "after": None,
        "measured_until": None,
        "measure_complete": False,
    }
    if rec.status == "implemented" and rec.before:
        end = min(decided + WINDOW, now)
        out.update(
            before=rec.before,
            after=page_numbers(rec.account_id, decided, end, rec.before.get("checkpoint")),
            measured_until=end.isoformat(),
            measure_complete=now >= decided + WINDOW,
        )
    return out


def records(account_id: int) -> list[dict[str, Any]]:
    now = now_utc()
    return [record_out(r, now) for r in SuggestionRecord.objects.filter(account_id=account_id).select_related("decided_by")]


def set_verdict(rec: SuggestionRecord, verdict: str | None, note: str, user_id: int) -> SuggestionRecord:
    rec.verdict = verdict
    rec.note = note.strip()[:500]
    rec.verdict_by_id = user_id if verdict else None
    rec.verdict_at = now_utc() if verdict else None
    rec.save(update_fields=["verdict", "note", "verdict_by", "verdict_at"])
    return rec
