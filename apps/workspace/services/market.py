"""A company's market profile, resolved: who it wants to reach, where, and when.

The one way to read it. What the company saved (settings_store section "market") wins; an empty value is filled
from the presets (common/constants/markets.py) of the first target country, and with no target countries, of the
company's own country (from sign-up). A country without a preset falls back to UTC, USD and Monday to Friday.
"""

from contextvars import ContextVar
from typing import Any

from apps.workspace.services import settings_store
from common.constants.markets import COUNTRIES, FALLBACK, INDUSTRIES, POSTING_HOURS
from common.timeutil import use_local
from core.models import Company

# The profile of the request's company, resolved once by use_company() (analytics read it for every post)
_current: ContextVar[tuple[int, dict[str, Any]] | None] = ContextVar("market_profile", default=None)


def _company(company_id: int | None) -> tuple[str, str | None]:
    """(name, country) of the company; ("", None) without one."""
    if company_id is None:
        return "", None
    return Company.objects.filter(id=company_id).values_list("name", "country").first() or ("", None)


def profile(company_id: int | None = None) -> dict[str, Any]:
    """company_id: as settings_store.get (None = the company of the request being served)."""
    if company_id is None and (hit := _current.get()) and hit[0] == settings_store.resolve_company(None):
        return hit[1]
    company_id = settings_store.resolve_company(company_id)
    saved = settings_store.get("market", company_id)
    name, home = _company(company_id)
    countries = saved["target_countries"] or ([home] if home else [])
    preset = COUNTRIES.get(countries[0]) if countries else None
    base = preset or FALLBACK

    cities = saved["target_cities"] or [c for iso in countries for c in COUNTRIES.get(iso, {}).get("cities", [])]
    industries = saved["target_industries"]
    custom_hours = saved["posting_start"] is not None
    country_names = [COUNTRIES[iso]["name"] if iso in COUNTRIES else iso for iso in countries]
    return {
        "company_name": name,
        "target_countries": countries,
        "target_country_names": country_names,
        # "Saudi Arabia", "Saudi Arabia and Qatar" style label for screens and suggestions; "your target market" when unknown
        "target_label": _join(country_names) or "your target market",
        "target_cities": cities,
        # Countries whose public holidays the calendar shows as notes (not days off), besides the target countries
        "holiday_countries": saved["holiday_countries"],
        "target_industries": industries,
        "target_industry_labels": [INDUSTRIES[i]["label"] for i in industries],
        "industry_keywords": [k for i in industries for k in INDUSTRIES[i]["keywords"]],
        # Words a LinkedIn location value must contain to count as the target market: country names (and other names
        # LinkedIn uses for them), then cities
        "location_keywords": [n.lower() for n in country_names]
        + [a for iso in countries for a in COUNTRIES.get(iso, {}).get("aka", [])] + cities,
        # Which target country a city belongs to (LinkedIn sometimes lists a place without its country, e.g. "Riyadh")
        "city_countries": _city_countries(countries, saved["target_cities"]),
        "time_zone": saved["time_zone"] or base["time_zone"],
        "currency": saved["currency"] or base["currency"],
        "work_days": saved["work_days"] or base["work_days"],
        "posting_hours": {
            "start": saved["posting_start"] if custom_hours else POSTING_HOURS["start"],
            "end": saved["posting_end"] if custom_hours else POSTING_HOURS["end"],
        },
        "topics": saved["topics"],
    }


def _city_countries(countries: list[str], custom_cities: list[str]) -> dict[str, str]:
    """{city: country name} for the target countries' main cities; cities the company typed in itself belong to its
    only target country, and to none when it has several (they still count, just not under one country)."""
    out = {c: COUNTRIES[iso]["name"] for iso in countries if iso in COUNTRIES for c in COUNTRIES[iso]["cities"]}
    if len(countries) == 1:
        name = COUNTRIES[countries[0]]["name"] if countries[0] in COUNTRIES else countries[0]
        out.update({c: name for c in custom_cities if c not in out})
    return out


def _join(names: list[str]) -> str:
    """["A"] -> "A"; ["A", "B", "C"] -> "A, B and C"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}" if names else ""


def use_company(company_id: int | None) -> None:
    """For the rest of this request: settings are this company's, and local time is its time zone and posting hours."""
    settings_store.use_company(company_id)
    if company_id is None:
        _current.set(None)
        use_local("UTC")
        return
    p = profile(company_id)
    _current.set((company_id, p))
    use_local(p["time_zone"], p["posting_hours"]["start"], p["posting_hours"]["end"])
