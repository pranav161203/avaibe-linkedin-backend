"""Targeting a post: the countries a page's followers are in, with LinkedIn's id for each.

The follower breakdown by country comes from the page's last LinkedIn sync (LinkedIn's export files have no country
list); its names are matched to LinkedIn's geo ids, which the sync stored in LinkedInName. A name that matches more
than one id is left out rather than guessed.
"""

from collections import Counter

from django.db.models import Max

from core.models import LinkedInName, PageAudience


def follower_countries(account_id: int) -> dict:
    """{"followers": total or None, "countries": [{"code", "name", "followers"}], most followers first}."""
    rows = PageAudience.objects.filter(account_id=account_id, audience="followers", dimension="country")
    last = rows.aggregate(m=Max("as_of"))["m"]
    if last is None:
        return {"followers": None, "countries": []}
    rows = list(rows.filter(as_of=last).order_by("-count", "value"))
    names = [r.value for r in rows]
    found = list(LinkedInName.objects.filter(kind="geo", name__in=names).values_list("name", "code"))
    once = {n for n, k in Counter(n for n, _ in found).items() if k == 1}
    code = {n: c for n, c in found if n in once}
    return {
        "followers": rows[0].total if rows else None,
        "countries": [{"code": code[r.value], "name": r.value, "followers": r.count} for r in rows if r.value in code],
    }


def resolve_targets(account_id: int, codes: list[str], kept: list[dict]) -> list[dict] | None:
    """The chosen countries as [{"code", "name"}], or None when a code is not one of the page's follower countries.
    Countries already on the post (`kept`) stay valid even if the follower list changed since."""
    known = {c["code"]: c["name"] for c in kept}
    known.update({c["code"]: c["name"] for c in follower_countries(account_id)["countries"]})
    if any(c not in known for c in codes):
        return None
    return [{"code": c, "name": known[c]} for c in dict.fromkeys(codes)]
