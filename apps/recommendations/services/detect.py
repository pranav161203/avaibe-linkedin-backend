"""Moving suggestions to Tracking by themselves, so the team rarely has to mark them.

- An AI post idea or brand trend idea is done when a post is saved from it in Create post (apps/content/views/planner.py → idea_used).
- A data-driven suggestion that stops appearing was resolved: the checklist item was ticked, the leads were updated,
  the posting gap closed, and so on. AI ideas are never "resolved" this way: they go when a new run replaces them.

What the app saw goes in the record's `how`; the team still judges whether it worked. Suggestions the app cannot see
(brand, outreach, SEO ideas) are marked by hand.
"""

import re

from apps.recommendations.services import tracking
from common.timeutil import now_utc
from core.models import SuggestionDecision, SuggestionSeen

_LEAD_IDS = re.compile(r"^(rule:lead:(?:reply|source|qual)):.+$")
_LEAD_TOPIC = re.compile(r"^(rule:lead:topic:[^:]+):\d+$")


def base_key(key: str) -> str:
    """A lead rule's key names the leads it is about ("rule:lead:reply:4,9"); answering one lead changes the key but
    not the suggestion, so it is followed by its key without them."""
    m = _LEAD_IDS.match(key) or _LEAD_TOPIC.match(key)
    return m.group(1) if m else key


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
    for base, item in current.items():
        row = seen.get(base)
        if row is None:
            SuggestionSeen.objects.create(
                account_id=account_id, key=base, title=item["title"][:300], area=item["area"][:30], first_seen=now, last_seen=now
            )
            continue
        SuggestionSeen.objects.filter(id=row.id).update(title=item["title"][:300], area=item["area"][:30], last_seen=now)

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
