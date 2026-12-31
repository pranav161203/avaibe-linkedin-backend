"""Targeting a post: the countries, industries and seniority levels of a page's followers, with LinkedIn's id for each.

The follower breakdowns come from the page's last LinkedIn sync (LinkedIn's export files have no ids); their names are
matched to LinkedIn's ids, which the sync stored in LinkedInName. A name that matches more than one id is left out
rather than guessed.
"""

from collections import Counter

from django.db.models import Max

from common.constants.publishing import TARGET_KINDS
from core.models import LinkedInName, PageAudience


class TargetError(Exception):
    """A chosen value is not one of the page's followers' (field = the planned post's target field)."""

    def __init__(self, field: str):
        super().__init__(field)
        self.field = field


def _options(account_id: int, kind: dict) -> tuple[list[dict], int | None]:
    """One kind's choices [{"code", "name", "followers"}], most followers first, and the follower total."""
    rows = PageAudience.objects.filter(account_id=account_id, audience="followers", dimension=kind["dimension"])
    last = rows.aggregate(m=Max("as_of"))["m"]
    if last is None:
        return [], None
    rows = list(rows.filter(as_of=last).order_by("-count", "value"))
    found = list(LinkedInName.objects.filter(kind=kind["names"], name__in=[r.value for r in rows]).values_list("name", "code"))
    once = {n for n, k in Counter(n for n, _ in found).items() if k == 1}
    code = {n: c for n, c in found if n in once}
    return [{"code": code[r.value], "name": r.value, "followers": r.count} for r in rows if r.value in code], rows[0].total


def follower_targets(account_id: int) -> dict:
    """{"followers": total or None, "geos" | "industries" | "seniorities": [{"code", "name", "followers"}]}."""
    out: dict = {"followers": None}
    for field, kind in TARGET_KINDS.items():
        out[field.removeprefix("target_")], total = _options(account_id, kind)
        out["followers"] = out["followers"] or total
    return out


def resolve_targets(account_id: int, chosen: dict[str, list[str]], kept: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """The chosen codes of each kind as [{"code", "name"}]; raises TargetError for a code that is not one of the page's
    followers'. Values already on the post (`kept`) stay valid even if the follower lists changed since."""
    options = follower_targets(account_id)
    out = {}
    for field in TARGET_KINDS:
        known = {c["code"]: c["name"] for c in kept.get(field, [])}
        known.update({c["code"]: c["name"] for c in options[field.removeprefix("target_")]})
        codes = chosen.get(field, [])
        if any(c not in known for c in codes):
            raise TargetError(field)
        out[field] = [{"code": c, "name": known[c]} for c in dict.fromkeys(codes)]
    return out
