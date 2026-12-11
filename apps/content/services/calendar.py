"""Content calendar: one page's posts (tracked and planned) and timing advice for a date range.

Dates (holidays, events) come from calendar_data.py.
"""

from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from typing import Any

from apps.analytics.services import performance as a
from apps.analytics.services import timing
from apps.workspace.services import calendar_data, market
from common.constants.markets import COUNTRIES
from common.constants.posts import CHECKPOINT_HOURS
from common.text import first_line
from common.timeutil import as_utc, slot_label, to_local
from core.models import Account, PlannedPost

MIN_TYPICAL = 5  # posts needed at the same age before "vs typical" is shown (same rule as the Posts page)


def title(caption: str | None) -> str:
    return first_line(caption, 120) or "(no caption)"


def _latest(snaps):
    return max(snaps, key=lambda s: CHECKPOINT_HOURS[s.checkpoint], default=None)


def posts_for(acc: Account, start: date, end: date) -> list[dict[str, Any]]:
    posts = a.load_posts(acc.id)
    # The typical post at each age, from ALL of this account's posts (not only the visible month)
    by_cp: dict[str, list[float]] = defaultdict(list)
    for p in posts:
        s = _latest(p.snapshots)
        if s and s.impressions is not None:
            by_cp[s.checkpoint].append(s.impressions)
    out = []
    for p in posts:
        local = to_local(as_utc(p.published_at))
        if not start <= local.date() <= end:
            continue
        s = _latest(p.snapshots)
        peers = by_cp.get(s.checkpoint, []) if s else []
        typical = median(peers) if len(peers) >= MIN_TYPICAL else None
        imp = s.impressions if s else None
        out.append(
            {
                "id": p.id,
                "ref": p.ref,
                "account_id": acc.id,
                "date": local.date().isoformat(),
                "time": local.strftime("%H:%M") if p.time_known else None,
                "format": p.format,
                "title": title(p.caption),
                "impressions": imp,
                "checkpoint": s.checkpoint if s else None,
                "vs_typical": round(imp / typical, 2) if imp is not None and typical else None,
            }
        )
    return out


def timing_advice(posts, start: date, end: date) -> dict[str, Any]:
    """Per date, from the posting-time model (timing.py): best slot, how the date compares with a normal day,
    a slot worth testing, and whether the model has proven itself on newer posts (backtest)."""
    m, n = timing.model_for(posts)
    if m is None:
        return {
            "ready": False,
            "posts_used": n,
            "reason": f"The time model needs at least {timing.MIN_POSTS} past posts with a known posting time (has {n}).",
        }
    need = a.min_slot_posts()
    bt = timing.backtest_verdict(posts)
    special = {k: timing._effect(m, k, m.special.get(k, 0.0), m.n_special.get(k, 0), label) for k, label in timing.SPECIAL.items()}
    days = {}
    d = start
    while d <= end:
        days[d.isoformat()] = timing.recommend(m, d, need)
        d += timedelta(days=1)
    return {"ready": True, "posts_used": n, "backtest": bt, "special": special, "days": days}


def planned_for(account_id: int, start: date, end: date) -> list[dict[str, Any]]:
    """Planned posts with a date in the range, not yet posted."""
    out = []
    for p in PlannedPost.objects.filter(account_id=account_id, scheduled_at__isnull=False).exclude(status="published"):
        local = to_local(as_utc(p.scheduled_at))
        if start <= local.date() <= end:
            out.append(
                {
                    "id": p.id,
                    "ref": p.ref,
                    "date": local.date().isoformat(),
                    "time": local.strftime("%H:%M"),
                    "slot": slot_label(local),
                    "format": p.format,
                    "status": p.status,
                    "title": title(p.caption),
                }
            )
    return sorted(out, key=lambda p: (p["date"], p["time"]))


def month(account: Account, start: date, end: date) -> dict[str, Any]:
    """Everything the calendar shows for one page between two dates."""
    first, last = calendar_data.covered_years()
    posts = sorted(posts_for(account, start, end), key=lambda p: (p["date"], p["time"] or ""))
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "posts": posts,
        "planned": planned_for(account.id, start, end),
        "items": calendar_data.items_between(start, end),
        "timing": timing_advice(a.load_posts(account.id), start, end),
        "dates_cover": [first, last],
        # Target or "also show" countries the holiday list doesn't cover yet, by name: the page says so
        "holidays_missing": holidays_missing(),
    }


def holidays_missing() -> list[str]:
    p = market.profile()
    wanted = dict.fromkeys(p["target_countries"] + p["holiday_countries"])
    return [COUNTRIES[c]["name"] if c in COUNTRIES else c for c in wanted if c not in calendar_data.COUNTRIES_WITH_HOLIDAYS]
