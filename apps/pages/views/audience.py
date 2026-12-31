"""A page's daily activity and its follower / visitor demographics, as imported from LinkedIn page exports."""

from collections import defaultdict
from datetime import date

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.permissions import check_account
from apps.analytics.services.metrics import page_audience_shares
from apps.pages.services import follower_targets
from common.constants.posts import PAGE_DAILY_FIELDS
from core.models import PageAudience, PageDaily


@api_view(["GET"])
def page_daily(request, account_id: int):
    """Daily page activity (impressions, page views, new followers...) imported from LinkedIn exports,
    oldest first. Dates are UTC days, as LinkedIn reports them."""
    check_account(request.user, account_id)
    rows = PageDaily.objects.filter(account_id=account_id).order_by("date")
    return Response([{"date": r.date.isoformat(), **{f: getattr(r, f) for f in PAGE_DAILY_FIELDS}} for r in rows])


@api_view(["GET"])
def page_audience(request, account_id: int):
    check_account(request.user, account_id)
    # One entry per (date, followers|visitors), oldest first, with computed shares
    groups: dict[tuple[date, str], list[PageAudience]] = defaultdict(list)
    for r in PageAudience.objects.filter(account_id=account_id).order_by("as_of", "id"):
        groups[(r.as_of, r.audience)].append(r)
    out = []
    for (as_of, audience), g in sorted(groups.items()):
        out.append(
            {
                "as_of": as_of.isoformat(),
                "audience": audience,
                "total": g[0].total,
                "rows": [
                    {"dimension": r.dimension, "value": r.value, "count": r.count, "pct": r.pct}
                    for r in sorted(g, key=lambda r: (r.dimension, -(r.count or 0), -(r.pct or 0)))
                ],
                "shares": page_audience_shares(g),
            }
        )
    return Response(out)


@api_view(["GET"])
def targets(request, account_id: int):
    """The countries, industries and seniority levels of the page's followers, for targeting a post (from the last
    LinkedIn sync)."""
    check_account(request.user, account_id)
    return Response(follower_targets(account_id))
