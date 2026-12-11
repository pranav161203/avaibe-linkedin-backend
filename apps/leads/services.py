"""Leads and the sales pipeline: which leads count as qualified, and the rules for saving one.
Business facts only (company, role, source, service, value): no personal names or contact details."""

from common.constants.leads import FOUNDER_SOURCES
from common.text import first_line
from common.timeutil import as_utc, now_utc, to_local
from core.models import Lead, Post


class LeadError(ValueError):
    """Something in the lead can't be saved; the message is safe to show."""


def is_qualified(x: Lead) -> bool | None:
    """The team's override if set; otherwise in the target market AND decision-maker (unknown if either is unknown)."""
    if x.qualified is not None:
        return x.qualified
    if x.in_target_market is False or x.decision_maker is False:
        return False
    if x.in_target_market and x.decision_maker:
        return True
    return None


def post_title(p: Post | None) -> str | None:
    return first_line(p.caption, 120) if p else None


def apply(x: Lead, data: dict, allowed_account_ids: list[int]) -> Lead:
    """Copy the sent fields onto the lead (new or existing) and keep it consistent. Doesn't save."""
    if data["source"] in FOUNDER_SOURCES and data["source"] != x.source:
        raise LeadError("Choose where the lead came from: the company page, a post, the website, a referral or an event")
    if data.get("post_id") is not None:
        post = Post.objects.filter(id=data["post_id"]).first()
        if not post or post.account_id not in allowed_account_ids:
            raise LeadError("Post not found")
    for k, v in data.items():
        setattr(x, k, v)
    if x.replied_at is not None:
        x.replied_at = as_utc(x.replied_at)  # times without a zone are taken as UTC
    # Closing date follows the stage: set when won/lost (today if not given), cleared when reopened
    if x.stage in ("won", "lost"):
        x.closed_on = x.closed_on or to_local(now_utc()).date()
    else:
        x.closed_on = None
    return x


def mark_replied(x: Lead) -> Lead:
    """The team has replied to this lead now (only the first reply is recorded)."""
    if x.replied_at is None:
        x.replied_at = now_utc()
        x.save(update_fields=["replied_at", "updated_at"])
    return x
