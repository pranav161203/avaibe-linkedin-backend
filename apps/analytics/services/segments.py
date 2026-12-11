"""Target-audience definitions: who counts as "relevant" for the company.

The target market (countries, cities, industries) comes from the market profile (Settings -> Market); the
decision-maker and job-function keywords from the audience definitions (Settings -> Audience definitions).
Values are matched case-insensitively as substrings of what LinkedIn shows
(e.g. "Dubai, United Arab Emirates" matches "dubai"); places (countries, cities) only as whole words.

Shares are computed from LinkedIn's audience breakdowns, which list only the
top values. A share is therefore a LOWER BOUND, not an exact figure.
Each segment uses one dimension, so dimensions are never added together
(that would double-count the same viewers).
"""

import re
from typing import Iterable

from apps.workspace.services import market, settings_store


def _cfg() -> dict:
    return settings_store.get("segments")


def _match(value: str, keywords: Iterable[str]) -> bool:
    v = value.lower()
    return any(k in v for k in keywords)


def has_place(value: str, name: str) -> bool:
    """Whether a lower-case location value names a place as whole words ("oman" is in "muscat, oman", not "romania")."""
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", value) is not None


def _share(rows: list[tuple[str, str, float]], dimension: str, keywords: Iterable[str]) -> float | None:
    """rows: (dimension, value, share 0..1). None if the dimension wasn't recorded."""
    dim_rows = [(v, s) for d, v, s in rows if d == dimension]
    if not dim_rows:
        return None
    return min(1.0, sum(s for v, s in dim_rows if _match(v, keywords)))


def target_share(rows: list[tuple[str, str, float]]) -> float | None:
    """The share of viewers in the target countries (and their cities), worked out country by country.

    For each target country: a country-level entry ("Saudi Arabia" alone) already includes its cities, so it is used
    alone; without one, its places are added up ("Riyadh, Saudi Arabia", or "Riyadh" alone for a known city). Places
    matching the company's own extra cities count once, unless their country was already counted whole.

    When LinkedIn's exact per-country counts are there (dimension "country", from the API sync), they are used instead:
    every country is listed, so the share is exact, not a lower bound."""
    p = market.profile()
    countries = {v.strip().lower(): s for d, v, s in rows if d == "country"}
    if countries:
        names = set(p["location_keywords"])  # the target countries' names, other names, and cities (never a country row)
        return min(1.0, sum(share for v, share in countries.items() if v in names))
    loc = [(v.strip().lower(), s) for d, v, s in rows if d == "location"]
    if not loc:
        return None
    counted: set[int] = set()
    whole: set[str] = set()  # countries counted from a country-level entry
    total = 0.0
    for name in (n.lower() for n in p["target_country_names"]):
        level = [i for i, (v, _) in enumerate(loc) if v == name]
        if level:
            whole.add(name)
            picked = level
        else:
            picked = [
                i for i, (v, _) in enumerate(loc)
                if i not in counted and (has_place(v, name) or any(p["city_countries"].get(c, "").lower() == name and has_place(v, c) for c in p["city_countries"]))
            ]
        total += sum(loc[i][1] for i in picked)
        counted.update(picked)
    for i, (v, s) in enumerate(loc):
        in_whole_country = any(has_place(v, name) for name in whole) or p["city_countries"].get(next((c for c in p["city_countries"] if has_place(v, c)), ""), "").lower() in whole
        if i not in counted and not in_whole_country and any(has_place(v, k) for k in p["location_keywords"]):
            total += s
    return min(1.0, total)


def industry_share(rows: list[tuple[str, str, float]]) -> float | None:
    """The share of viewers in the target industries; None when the company targets every industry."""
    keywords = market.profile()["industry_keywords"]
    return _share(rows, "industry", keywords) if keywords else None


def decision_maker_share(rows: list[tuple[str, str, float]]) -> float | None:
    c = _cfg()
    s = _share(rows, "seniority", c["decision_seniority"]) if c["decision_seniority"] else None
    return s if s is not None else _share(rows, "job_title", c["decision_titles"])


def tech_share(rows: list[tuple[str, str, float]]) -> float | None:
    return _share(rows, "job_function", _cfg().get("tech_functions", []))


def partner_share(rows: list[tuple[str, str, float]]) -> float | None:
    return _share(rows, "job_function", _cfg().get("partner_functions", []))


def all_shares(rows: list[tuple[str, str, float]]) -> dict[str, float | None]:
    return {
        "target_share": target_share(rows),
        "industry_share": industry_share(rows),
        "decision_maker_share": decision_maker_share(rows),
        # The other audience groups tracked (by job function); groups overlap, so they don't add up to 100%
        "tech_share": tech_share(rows),
        "partner_share": partner_share(rows),
    }
