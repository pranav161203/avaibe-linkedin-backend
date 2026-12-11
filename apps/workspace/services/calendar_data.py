"""Dates the content calendar shows: public holidays, special periods, events and awareness days, each for a country
(ISO code) or for everywhere ("").

Public holidays come from the `holidays` library (official national holidays for every country the app offers,
updated with the library; Islamic holidays ahead are its estimates, shown as "expected"). The other dates are the
app's own, below: Ramadan, summer, school breaks, events, awareness days and quarter ends.

A company sees the dates of its target countries (Settings -> Market) and the global ones; public holidays of the extra
countries it chose under "Also show holidays for" appear as notes, not days off (for_market below).

kind: holiday | period | event | awareness | business (served as other_holiday for an "also show" country)
status: confirmed | expected
"""

import re
from datetime import date
from functools import lru_cache
from typing import Any

import holidays

from apps.workspace.services import market
from common.constants.markets import COUNTRIES

_E = list[dict[str, Any]]

# The years the calendar covers
YEARS = (2025, 2026, 2027)


def _d(s: str) -> date:
    return date.fromisoformat(s)


# (start, end inclusive, title, kind, country, status, note)
_ITEMS: list[tuple[str, str, str, str, str, str, str]] = [
    # ---- Special periods ----
    ("2026-02-18", "2026-03-19", "Ramadan", "period", "", "confirmed", "Shorter working hours; people are online later in the evening"),
    ("2027-02-08", "2027-03-09", "Ramadan", "period", "", "expected", "Depends on the moon sighting"),
    ("2026-07-01", "2026-08-31", "Summer", "period", "AE", "confirmed", "Many residents travel; activity is usually lower"),
    ("2027-07-01", "2027-08-31", "Summer", "period", "AE", "confirmed", "Many residents travel; activity is usually lower"),
    ("2025-12-08", "2026-01-04", "UAE school winter break", "period", "AE", "confirmed", "MoE calendar 2025–26; some private schools differ"),
    ("2026-03-16", "2026-03-29", "UAE school spring break", "period", "AE", "confirmed", "MoE calendar 2025–26; some private schools differ"),
    ("2026-07-03", "2026-08-30", "UAE school summer break", "period", "AE", "confirmed", "Classes resumed on 31 August"),
    ("2026-10-12", "2026-10-18", "UAE school mid-term break", "period", "AE", "confirmed", "MoE calendar 2026–27"),
    ("2026-12-14", "2027-01-03", "UAE school winter break", "period", "AE", "confirmed", "MoE calendar 2026–27"),
    ("2027-04-05", "2027-04-11", "UAE school spring break", "period", "AE", "confirmed", "MoE calendar 2026–27"),
    ("2027-07-03", "2027-08-31", "UAE school summer break", "period", "AE", "expected", "The 2026–27 school year ends on 2 July"),
    # ---- Industry events ----
    ("2026-11-10", "2026-11-12", "GESS Dubai (education)", "event", "AE", "confirmed", "Dubai World Trade Centre: schools, edtech, LMS"),
    ("2026-12-07", "2026-12-11", "GITEX Global", "event", "AE", "confirmed", "Moved to December and to Expo City Dubai this year"),
    # ---- Awareness days worth a post ----
    ("2026-01-24", "2026-01-24", "International Day of Education", "awareness", "", "confirmed", ""),
    ("2026-02-10", "2026-02-10", "Safer Internet Day", "awareness", "", "confirmed", "Second Tuesday of February"),
    ("2026-03-08", "2026-03-08", "International Women's Day", "awareness", "", "confirmed", ""),
    ("2026-08-28", "2026-08-28", "Emirati Women's Day", "awareness", "AE", "confirmed", ""),
    ("2026-10-01", "2026-10-31", "Cybersecurity Awareness Month", "awareness", "", "confirmed", ""),
    ("2026-10-05", "2026-10-05", "World Teachers' Day", "awareness", "", "confirmed", ""),
    ("2026-11-03", "2026-11-03", "UAE Flag Day", "awareness", "AE", "confirmed", ""),
    ("2027-01-24", "2027-01-24", "International Day of Education", "awareness", "", "confirmed", ""),
    ("2027-02-09", "2027-02-09", "Safer Internet Day", "awareness", "", "confirmed", "Second Tuesday of February"),
    ("2027-03-08", "2027-03-08", "International Women's Day", "awareness", "", "confirmed", ""),
    ("2027-08-28", "2027-08-28", "Emirati Women's Day", "awareness", "AE", "confirmed", ""),
    ("2027-10-01", "2027-10-31", "Cybersecurity Awareness Month", "awareness", "", "confirmed", ""),
    ("2027-10-05", "2027-10-05", "World Teachers' Day", "awareness", "", "confirmed", ""),
    ("2027-11-03", "2027-11-03", "UAE Flag Day", "awareness", "AE", "confirmed", ""),
]

# Quarter ends: a useful hook for finance and operations content everywhere
_QUARTER_ENDS = ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30", "2026-12-31", "2027-03-31", "2027-06-30", "2027-09-30", "2027-12-31"]

# The countries whose public holidays the library knows
COUNTRIES_WITH_HOLIDAYS = set(holidays.list_supported_countries())

# Which periods the posting-time model treats as their own kind of day
PERIOD_TAGS = {"Ramadan": "ramadan", "Summer": "summer"}

_MARKS = re.compile(r"\s*\((estimated|observed)\)", re.IGNORECASE)


def _base(name: str) -> str:
    """ "Eid al-Fitr Holiday (observed)" -> "Eid al-Fitr": consecutive days of one holiday share a base name."""
    return re.sub(r"\s+Holiday$", "", _MARKS.sub("", name)).strip()


@lru_cache(maxsize=64)
def public_holidays(country: str) -> tuple[tuple[str, str, str, str, str, str, str], ...]:
    """A country's public holidays as rows like _ITEMS, consecutive days of the same holiday joined into one."""
    if country not in COUNTRIES_WITH_HOLIDAYS:
        return ()
    found = holidays.country_holidays(country, years=YEARS, language="en_US")
    days: list[tuple[date, str, bool]] = []
    for day, names in sorted(found.items()):
        for name in names.split("; "):
            days.append((day, _base(name), "estimated" in name.lower()))
    out: list[tuple[str, str, str, str, str, str, str]] = []
    for day, name, estimated in days:
        last = out[-1] if out else None
        if last and last[2] == name and 0 < (day - _d(last[1])).days <= 2:  # same holiday, at most one day apart
            status = "expected" if estimated or last[5] == "expected" else "confirmed"
            out[-1] = (last[0], day.isoformat(), name, "holiday", country, status, last[6])
            continue
        note = "Estimated date; depends on the moon sighting" if estimated else ""
        out.append((day.isoformat(), day.isoformat(), name, "holiday", country, "expected" if estimated else "confirmed", note))
    return tuple(out)


def all_items(countries: tuple[str, ...] = ()) -> _E:
    """The app's own dates, plus the public holidays of the given countries."""
    rows = list(_ITEMS) + [r for c in countries for r in public_holidays(c)]
    out: _E = [{"start": s, "end": e, "title": t, "kind": k, "country": c, "status": st, "note": n} for s, e, t, k, c, st, n in rows]
    for q in _QUARTER_ENDS:
        out.append(
            {
                "start": q,
                "end": q,
                "title": "Quarter end",
                "kind": "business",
                "country": "",
                "status": "confirmed",
                "note": "Many businesses close their books for the quarter",
            }
        )
    return out


def for_market() -> _E:
    """The dates for the request's company: global ones, its target countries' ones, and the public holidays of its
    extra holiday countries (kind other_holiday). Each carries the country's name ("" for global ones) and a tag for
    Ramadan and summer."""
    p = market.profile()
    targets, extra = set(p["target_countries"]), set(p["holiday_countries"]) - set(p["target_countries"])
    out: _E = []
    for i in all_items(tuple(dict.fromkeys([*p["target_countries"], *p["holiday_countries"]]))):
        c = i["country"]
        if c and c not in targets and not (i["kind"] == "holiday" and c in extra):
            continue
        kind = "other_holiday" if c in extra else i["kind"]
        tag = PERIOD_TAGS.get(i["title"]) if i["kind"] == "period" else None
        out.append({**i, "kind": kind, "country": COUNTRIES[c]["name"] if c in COUNTRIES else c, "tag": tag})
    return out


def items_between(start: date, end: date) -> _E:
    """The company's dates overlapping start..end (inclusive)."""
    return [i for i in for_market() if _d(i["start"]) <= end and _d(i["end"]) >= start]


def covered_years() -> tuple[int, int]:
    return YEARS[0], YEARS[-1]


__all__ = ["COUNTRIES_WITH_HOLIDAYS", "all_items", "covered_years", "for_market", "items_between", "public_holidays"]
