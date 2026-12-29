"""Moving suggestions to Tracking by themselves, so the team rarely has to mark them.

- An AI post idea or brand trend idea is done when a post is saved from it in Create post (apps/content/views/planner.py → idea_used).
- A data-driven suggestion that names a slot, format or topic (its `match`, apps/recommendations/services/rules.py)
  is done once enough posts published since it appeared follow it (FOLLOW_POSTS).
- A data-driven suggestion that stops appearing was resolved: the checklist item was ticked, the leads were updated,
  the posting gap closed, and so on. AI ideas are never "resolved" this way: they go when a new run replaces them.

What the app saw goes in the record's `how`; the team still judges whether it worked. Suggestions the app cannot see
(brand, outreach, SEO ideas) are marked by hand.
"""

import re
from datetime import datetime
from typing import Any

from apps.analytics.services.performance import load_posts
from apps.recommendations.services import rules, tracking
from common.timeutil import as_utc, local_zone, now_utc, slot_label
from core.models import Post, SuggestionDecision, SuggestionSeen

# Posts published since a suggestion appeared that must follow it before it counts as done
FOLLOW_POSTS = {"timing": 2, "format": 2, "topic-more": 1}
_LEAD_IDS = re.compile(r"^(rule:lead:(?:reply|source|qual)):.+$")
_LEAD_TOPIC = re.compile(r"^(rule:lead:topic:[^:]+):\d+$")


def base_key(key: str) -> str:
    """A lead rule's key names the leads it is about ("rule:lead:reply:4,9"); answering one lead changes the key but
    not the suggestion, so it is followed by its key without them."""
    m = _LEAD_IDS.match(key) or _LEAD_TOPIC.match(key)
    return m.group(1) if m else key


def _follows(p: Post, match: dict[str, Any]) -> bool:
    if "topic" in match and p.topic != match["topic"]:
        return False
    if "format" in match and p.format != match["format"]:
        return False
    if "day" in match:
        local = as_utc(p.published_at).astimezone(local_zone())
        if not p.time_known or local.strftime("%A") != match["day"] or slot_label(local) != match["slot"]:
            return False
    return True


def _followed(posts: list[Post], match: dict[str, Any], since: datetime) -> int:
    return sum(1 for p in posts if as_utc(p.published_at) >= as_utc(since) and _follows(p, match))


def mark_done(account_id: int, key: str, title: str, area: str, how: str) -> None:
    """Record a suggestion as done without anyone marking it, and close it on the Suggestions page."""
    previous = SuggestionDecision.objects.filter(account_id=account_id, key=key).values_list("status", flat=True).first()
    if previous in ("implemented", "not_implemented"):
        return  # the team already decided
    tracking.record_decision(account_id, key, previous, "implemented", None, title, area, how=how)
    SuggestionDecision.objects.update_or_create(account_id=account_id, key=key, defaults={"status": "implemented", "until": None, "decided_by": None})


def idea_used(account_id: int, key: str, title: str) -> None:
    """A post was saved in Create post from an AI idea (Suggestions) or a brand trend idea (Brand chip)."""
    area = "brand" if key.startswith("trend:") else "content"
    mark_done(account_id, key, title, area, "A post was saved from this idea in Create post")


def check(account_id: int, shown: list[dict[str, str]]) -> int:
    """Compare the data-driven suggestions on the page now (`shown`: key, title, area) with the ones seen before.
    Returns how many moved to Tracking."""
    now = now_utc()
    current = {base_key(s["key"]): s for s in shown if s["key"].startswith("rule:")}
    seen = {s.key: s for s in SuggestionSeen.objects.filter(account_id=account_id)}
    decided = set(SuggestionDecision.objects.filter(account_id=account_id).values_list("key", flat=True))
    moved = 0

    posts = load_posts(account_id)
    matches = {f"rule:{s['id']}": s["match"] for s in rules.build(posts)["suggestions"] if s.get("match")}
    for base, item in current.items():
        row = seen.get(base)
        if row is None:
            SuggestionSeen.objects.create(
                account_id=account_id, key=base, title=item["title"][:300], area=item["area"][:30], first_seen=now, last_seen=now
            )
            continue
        SuggestionSeen.objects.filter(id=row.id).update(title=item["title"][:300], area=item["area"][:30], last_seen=now)
        rule_id = item["key"].removeprefix("rule:")
        if item["key"] in decided or rule_id not in FOLLOW_POSTS or item["key"] not in matches:
            continue
        n = _followed(posts, matches[item["key"]], row.first_seen)
        if n >= FOLLOW_POSTS[rule_id]:
            mark_done(
                account_id,
                item["key"],
                item["title"],
                item["area"],
                f"{n} post{'s' if n != 1 else ''} since {'have' if n != 1 else 'has'} followed it",
            )
            moved += 1

    for base, row in seen.items():
        if base in current:
            continue
        if not any(base_key(k) == base for k in decided):
            tracking.record_decision(
                account_id, base, None, "implemented", None, row.title, row.area, how="No longer showing: the gap it pointed at has closed"
            )
            moved += 1
        row.delete()
    return moved
