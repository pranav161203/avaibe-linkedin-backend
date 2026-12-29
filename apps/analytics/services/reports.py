"""Summaries of a page's posts at one checkpoint: overview, rankings, formats, best posting times, groups (topic,
weekday...), consistency, and snapshots due. Built on the rows from performance.py; used by the analytics
endpoints, the rule-based suggestions and Claude's context."""

from collections import defaultdict
from datetime import timedelta
from statistics import median
from typing import Any

from apps.analytics.services.metrics import click_rate, engagement_rate
from apps.analytics.services.performance import (
    FORMAT_TIME_METRIC,
    Row,
    build_rows,
    classify,
    main_checkpoint,
    median_of,
    min_slot_posts,
    row_out,
    total_of,
)
from apps.workspace.services import settings_store
from common.constants.posts import CHECKPOINT_HOURS, FORMATS, RISING_MIN_CHANGE, RISING_MIN_POSTS
from common.timeutil import DAYS, as_utc, now_utc, slot_label, slot_labels, to_local
from core.models import Post


def _audience_stats(rows: list[Row]) -> dict[str, Any]:
    return {
        "posts_with_audience": sum(1 for r in rows if r.has_audience),
        "median_target_share": median_of([r.value("target_share") for r in rows]),
        "median_industry_share": median_of([r.value("industry_share") for r in rows]),
        "median_decision_maker_share": median_of([r.value("decision_maker_share") for r in rows]),
        "median_target_impressions": median_of([r.value("target_impressions") for r in rows]),
        "median_industry_impressions": median_of([r.value("industry_impressions") for r in rows]),
    }


def overview(posts: list[Post], checkpoint: str) -> dict[str, Any]:
    rows = build_rows(posts, checkpoint)
    snaps = [r.snap for r in rows]
    return {
        **_audience_stats(rows),
        "checkpoint": checkpoint,
        "suggested_checkpoint": main_checkpoint(posts),
        "posts_total": len(posts),
        "posts_time_unknown": sum(1 for p in posts if not p.time_known),
        "posts_untagged": sum(1 for p in posts if p.format == "untagged"),
        "posts_topic_suggested": sum(1 for p in posts if p.topic_suggested),
        "posts_at_checkpoint": len(rows),
        "median_impressions": median_of([s.impressions for s in snaps]),
        "median_engagement_rate": median_of([engagement_rate(s) for s in snaps]),
        "median_click_rate": median_of([click_rate(s) for s in snaps]),
        "total_clicks": total_of([s.clicks for s in snaps]),
        "total_followers_gained": total_of([s.followers_gained for s in snaps]),
    }


def rankings(posts: list[Post], checkpoint: str, metric: str, limit: int) -> dict[str, Any]:
    rows = build_rows(posts, checkpoint)
    labels = classify(rows, metric)
    valued = [r for r in rows if r.value(metric) is not None]
    valued.sort(key=lambda r: r.value(metric), reverse=True)
    top = valued[:limit]
    bottom = list(reversed(valued[-limit:])) if len(valued) > limit else []
    return {
        "metric": metric,
        "checkpoint": checkpoint,
        "top": [row_out(r, metric, labels) for r in top],
        "bottom": [row_out(r, metric, labels) for r in bottom],
        "note": None if bottom else f"Bottom list appears once there are more than {limit} posts.",
    }


def classifications(posts: list[Post], checkpoint: str, metric: str) -> dict[int, dict[str, Any]]:
    return classify(build_rows(posts, checkpoint), metric)


def format_comparison(posts: list[Post], checkpoint: str) -> list[dict[str, Any]]:
    rows = build_rows(posts, checkpoint)
    groups: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        groups[r.post.format].append(r)
    out = []
    for fmt in FORMATS:
        g = groups.get(fmt, [])
        key_metric = FORMAT_TIME_METRIC[fmt]
        out.append(
            {
                "format": fmt,
                "posts": len(g),
                "median_impressions": median_of([r.snap.impressions for r in g]),
                "median_engagement_rate": median_of([engagement_rate(r.snap) for r in g]),
                "median_clicks": median_of([r.snap.clicks for r in g]),
                "median_comments": median_of([r.snap.comments for r in g]),
                "key_metric": key_metric,
                "median_key_metric": median_of([r.value(key_metric) for r in g]),
                "followers_gained": total_of([r.snap.followers_gained for r in g]),
                **_audience_stats(g),
            }
        )
    return out


def heatmap(posts: list[Post], checkpoint: str, metric: str, fmt: str | None) -> dict[str, Any]:
    all_rows = build_rows(posts, checkpoint, fmt=fmt)
    # Posts with only a date (LinkedIn export) have no time slot: leave them out rather than guess.
    rows = [r for r in all_rows if r.post.time_known]
    # Only posts that recorded the metric count: n always matches the median shown.
    cells: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in rows:
        v = r.value(metric)
        if v is not None:
            cells[(r.local.strftime("%A"), slot_label(r.local))].append(v)

    need = min_slot_posts()
    # The typical post (median over every timed post), so each slot can be shown as "1.4× your typical post"
    all_vals = [v for vals in cells.values() for v in vals]
    out_cells = []
    for day in DAYS:
        for slot in slot_labels():
            vals = cells.get((day, slot), [])
            out_cells.append(
                {
                    "day": day,
                    "slot": slot,
                    "posts": len(vals),
                    "median": median(vals) if vals else None,
                    "low_confidence": len(vals) < need,
                }
            )
    return {
        "metric": metric,
        "checkpoint": checkpoint,
        "format": fmt,
        "days": DAYS,
        "slots": slot_labels(),
        "min_posts_per_slot": need,
        "overall_median": median(all_vals) if all_vals else None,
        "posts_without_time": len(all_rows) - len(rows),
        "cells": out_cells,
        "suggestion": _suggest(out_cells),
    }


def _suggest(cells: list[dict[str, Any]]) -> dict[str, Any] | None:
    eligible = [c for c in cells if not c["low_confidence"] and c["median"] is not None]
    if not eligible:
        return None
    best = max(eligible, key=lambda c: c["median"])
    return {"day": best["day"], "slot": best["slot"], "median": best["median"], "posts": best["posts"]}


def best_slots(posts: list[Post], checkpoint: str) -> list[dict[str, Any]]:
    out = []
    for fmt in FORMATS:
        metric = FORMAT_TIME_METRIC[fmt]
        hm = heatmap(posts, checkpoint, metric, fmt)
        n = sum(c["posts"] for c in hm["cells"])
        out.append({"format": fmt, "metric": metric, "posts": n, "suggestion": hm["suggestion"]})
    return out


def groups(posts: list[Post], checkpoint: str, by: str) -> list[dict[str, Any]]:
    rows = build_rows(posts, checkpoint)
    buckets: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        p = r.post
        if by == "hashtag":
            keys = p.hashtags or ["(none)"]
        elif by == "keyword":
            keys = p.keywords or ["(none)"]
        elif by == "hashtag_combo":
            keys = [" ".join(sorted(p.hashtags)) if p.hashtags else "(none)"]
        elif by == "weekday":
            # Day of week works for date-only posts too (local date)
            keys = [r.local.strftime("%A")]
        else:
            keys = [getattr(p, by) or "(not set)"]
        for k in keys:
            buckets[k].append(r)

    out = []
    for k, g in buckets.items():
        out.append(
            {
                "key": k,
                "posts": len(g),
                "median_impressions": median_of([r.snap.impressions for r in g]),
                "median_engagement_rate": median_of([engagement_rate(r.snap) for r in g]),
                "median_comments": median_of([r.snap.comments for r in g]),
                "median_clicks": median_of([r.snap.clicks for r in g]),
                "followers_gained": total_of([r.snap.followers_gained for r in g]),
                **_audience_stats(g),
            }
        )
    if by == "weekday":
        out.sort(key=lambda x: DAYS.index(x["key"]))  # Monday first, so the week reads in order
        return out
    # Relevant reach first where audience data exists, then raw impressions
    out.sort(key=lambda x: (x["median_target_impressions"] or 0, x["median_impressions"] or 0), reverse=True)
    return out


def _window_stats(rows: list[Row]) -> dict[str, Any]:
    snaps = [r.snap for r in rows]
    return {
        "posts": len(rows),
        "total_impressions": total_of([s.impressions for s in snaps]),
        "median_impressions": median_of([s.impressions for s in snaps]),
        "median_engagement_rate": median_of([engagement_rate(s) for s in snaps]),
        "total_clicks": total_of([s.clicks for s in snaps]),
        "followers_gained": total_of([s.followers_gained for s in snaps]),
        **_audience_stats(rows),
    }


def _trend(cur: float | None, prev: float | None) -> str:
    if cur is None or prev is None or prev == 0:
        return "unknown"
    change = (cur - prev) / prev
    t = settings_store.get("performance")["trend_threshold"]
    if change > t:
        return "improving"
    if change < -t:
        return "declining"
    return "stable"


def rising_topics(posts: list[Post], checkpoint: str, days: int = 30, limit: int = 3) -> list[dict[str, Any]]:
    """Topics whose median impressions per post rose in the last `days` against the `days` before, on the page's own
    posts: what its LinkedIn audience is warming to now. Each window needs RISING_MIN_POSTS posts on the topic."""
    now = now_utc()
    cur = build_rows(posts, checkpoint, since=now - timedelta(days=days), until=now)
    prev = build_rows(posts, checkpoint, since=now - timedelta(days=2 * days), until=now - timedelta(days=days))

    def medians(rows: list[Row]) -> dict[str, tuple[int, float]]:
        by: dict[str, list[float]] = defaultdict(list)
        for r in rows:
            v = r.value("impressions")
            if r.post.topic and v is not None:
                by[r.post.topic].append(v)
        return {k: (len(v), median(v)) for k, v in by.items() if len(v) >= RISING_MIN_POSTS}

    now_m, before = medians(cur), medians(prev)
    out = [
        {"topic": t, "posts": n, "median_impressions": round(m), "before": round(before[t][1]), "change": m / before[t][1] - 1}
        for t, (n, m) in now_m.items()
        if t in before and before[t][1] > 0 and m / before[t][1] - 1 >= RISING_MIN_CHANGE
    ]
    out.sort(key=lambda x: x["change"], reverse=True)
    return [{**x, "change": f"{x['change'] * 100:+.0f}%"} for x in out[:limit]]


def consistency(posts: list[Post], checkpoint: str) -> dict[str, Any]:
    now = now_utc()
    windows = []
    for days in (7, 30, 90):
        cur_start = now - timedelta(days=days)
        prev_start = cur_start - timedelta(days=days)
        cur = _window_stats(build_rows(posts, checkpoint, since=cur_start, until=now))
        prev = _window_stats(build_rows(posts, checkpoint, since=prev_start, until=cur_start))
        windows.append(
            {
                "days": days,
                "current": cur,
                "previous": prev,
                "median_impressions_trend": _trend(cur["median_impressions"], prev["median_impressions"]),
                "engagement_rate_trend": _trend(cur["median_engagement_rate"], prev["median_engagement_rate"]),
                "followers_trend": _trend(cur["followers_gained"], prev["followers_gained"]),
                "target_impressions_trend": _trend(cur["median_target_impressions"], prev["median_target_impressions"]),
            }
        )

    # Posts per week (local weeks starting Monday), last 12 weeks, all posts regardless of snapshots
    this_monday = to_local(now).replace(hour=0, minute=0, second=0, microsecond=0)
    this_monday -= timedelta(days=this_monday.weekday())
    weekly = []
    for i in range(11, -1, -1):
        start = this_monday - timedelta(weeks=i)
        end = start + timedelta(weeks=1)
        n = sum(1 for p in posts if start <= to_local(p.published_at) < end)
        weekly.append({"week_start": start.strftime("%Y-%m-%d"), "posts": n})

    # Is one format carrying the account? (share of impressions, last 90 days)
    rows90 = build_rows(posts, checkpoint, since=now - timedelta(days=90))
    by_fmt: dict[str, int] = defaultdict(int)
    for r in rows90:
        by_fmt[r.post.format] += r.snap.impressions or 0
    total = sum(by_fmt.values())
    share = [
        {"format": f, "impressions": v, "share": (v / total) if total else None}
        for f, v in sorted(by_fmt.items(), key=lambda kv: kv[1], reverse=True)
    ]
    dominant = share[0] if share and total and share[0]["share"] >= 0.6 else None

    counts = [w["posts"] for w in weekly]
    return {
        "checkpoint": checkpoint,
        "windows": windows,
        "weekly_posts": weekly,
        "weeks_without_posts": sum(1 for c in counts if c == 0),
        "format_share_90d": share,
        "dominant_format_90d": dominant,
    }


def capture_window(cp: str) -> tuple[int, int]:
    """(open, close) in hours after publishing during which a checkpoint can still be
    captured honestly. LinkedIn only shows running totals, so once the next checkpoint
    arrives the earlier one is missed, not merely late. The 7d checkpoint closes after 9 days."""
    order = list(CHECKPOINT_HOURS)
    i = order.index(cp)
    close = CHECKPOINT_HOURS[order[i + 1]] if i + 1 < len(order) else CHECKPOINT_HOURS[cp] + 48
    return CHECKPOINT_HOURS[cp], close


def due_snapshots(posts: list[Post]) -> list[dict[str, Any]]:
    """Checkpoints that are open for capture now and have no snapshot yet."""
    now = now_utc()
    out = []
    for p in posts:
        pub = as_utc(p.published_at)
        have = {s.checkpoint for s in p.snapshots}
        for cp in CHECKPOINT_HOURS:
            open_h, close_h = capture_window(cp)
            due = pub + timedelta(hours=open_h)
            closes = pub + timedelta(hours=close_h)
            if cp not in have and due <= now < closes:
                out.append(
                    {
                        "post_id": p.id,
                        "topic": p.topic,
                        "format": p.format,
                        "checkpoint": cp,
                        "due_at": due.isoformat(),
                        "due_at_local": to_local(due).strftime("%Y-%m-%d %H:%M"),
                        "hours_late": round((now - due).total_seconds() / 3600, 1),
                        "closes_at": closes.isoformat(),
                        "closes_at_local": to_local(closes).strftime("%Y-%m-%d %H:%M"),
                    }
                )
    out.sort(key=lambda d: d["due_at"])
    return out
