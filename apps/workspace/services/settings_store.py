"""Editable Settings sections, kept per company: audience definitions ("segments"), performance rules
("performance"), the brand kit ("brand") and the market profile ("market": what the company saved; the
resolved profile, with presets filled in, comes from apps/workspace/services/market.py). Stored in company_settings and cached in memory for a short time.
Defaults apply until a company changes a section.

Which company: an explicit company_id, or else the company of the request being served. That is set from the
signed-in person's company, and narrowed to the account's company whenever an endpoint checks an account
(apps.accounts.auth.permissions.check_account), so analytics code can call get() without passing the company around.

The cache refreshes every CACHE_SECONDS so several server processes stay in step."""

import json
import time
from contextvars import ContextVar
from copy import deepcopy
from typing import Any

from apps.workspace.serializers import SETTINGS_SERIALIZERS
from common.audit import stamp
from common.params import flatten_errors
from core.models import CompanySetting

CACHE_SECONDS = 30
DEFAULTS: dict[str, dict[str, Any]] = {
    "segments": {
        # Who counts as the target market (countries, cities, industries) is the market profile's job, not this one's
        # LinkedIn seniority levels that count as decision-makers
        "decision_seniority": ["owner", "partner", "cxo", "vp", "director"],
        # Fallback when only job titles are available
        "decision_titles": [
            "ceo",
            "founder",
            "owner",
            "principal",
            "head of school",
            "director",
            "managing director",
            "general manager",
            "cto",
            "cio",
            "chairman",
            "president",
        ],
        # LinkedIn job functions that count as technology professionals (CTOs, IT managers, engineers, consultants)
        "tech_functions": ["engineering", "information technology"],
        # LinkedIn job functions that count as potential partners (consultants, business development, agencies)
        "partner_functions": ["business development", "consulting"],
    },
    "performance": {
        "min_history": 8,  # posts needed before labelling against a baseline
        "min_slot_posts": 3,  # posts needed in a day/time cell before it can be suggested
        # Percentile cut-offs within the account's own history
        "cut_high": 0.90,
        "cut_above": 0.65,
        "cut_average": 0.35,
        "cut_below": 0.10,
        "trend_threshold": 0.10,  # change vs previous period that counts as improving/declining
    },
    "brand": {
        # What Claude needs to know about the company (edited in Settings → Claude). Empty until the company fills it in.
        "company_summary": "",
        "website": "",
        "services": [],
        "target_segments": [],
        "differentiators": [],
        "proof_points": [],
        "voice": "Professional, practical and aware of the target market. Plain English, specific examples, no hype or buzzwords.",
        "always": [],
        "example_posts": [],
        "avoid": [
            "Claims that can't be verified",
            "Naming clients or results without written permission",
            "Spammy or mass outreach, engagement bait",
        ],
        "competitors": [],
        "languages": ["English"],
    },
    "market": {
        # Empty values mean "automatic": filled from the presets of the target countries (or the company's country)
        "target_countries": [],  # ISO codes, e.g. ["AE"]
        "target_industries": [],  # keys of common.constants.markets.INDUSTRIES; empty = every industry
        "target_cities": [],
        "holiday_countries": [],  # ISO codes whose public holidays the calendar also shows (where much of the audience is)
        "time_zone": "",
        "currency": "",
        "work_days": [],  # 0 = Monday ... 6 = Sunday
        "posting_start": None,  # hour, local time
        "posting_end": None,
        # The company's post topics, used to tag imported posts from their captions (apps/brand/services/topics.py):
        # {"name", "keywords": [regular expressions], "industry", "rule": "" | "opening" | "fallback", "covers": [names]}
        "topics": [],
    },
}


# ------------------------------------------------------------------ validation


class SettingsError(ValueError):
    """A section that doesn't pass its checks. errors: [{"loc": [...], "msg": "..."}], the first one is shown."""

    def __init__(self, errors: list[dict]):
        self.errors = errors
        super().__init__("; ".join(e["msg"] for e in errors))

    def first(self) -> str:
        """The first problem as a sentence: "field: message", or just the message when it is about the whole section."""
        err = self.errors[0]
        where = ".".join(str(x) for x in err["loc"])
        return f"{where}: {err['msg']}" if where else err["msg"]


def _validate(section: str, value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TypeError("Expected a JSON object")
    s = SETTINGS_SERIALIZERS[section](data=value)
    if not s.is_valid():
        raise SettingsError(flatten_errors(s.errors))
    return json.loads(json.dumps(s.validated_data))  # plain dicts and lists, as stored


# ------------------------------------------------------------------ which company

_company: ContextVar[int | None] = ContextVar("settings_company", default=None)


def use_company(company_id: int | None) -> None:
    """Set the company for the rest of this request (reset at the start of each request by the middleware)."""
    _company.set(company_id)


def resolve_company(company_id: int | None) -> int | None:
    """Explicit id, else the request's company. None means the defaults (never another company's settings)."""
    return company_id if company_id is not None else _company.get()


# ------------------------------------------------------------------ reading and writing

_cache: dict[int | None, tuple[float, dict[str, dict[str, Any]]]] = {}


def _load(company_id: int | None, force: bool = False) -> dict[str, dict[str, Any]]:
    hit = _cache.get(company_id)
    if hit and not force and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    fresh = deepcopy(DEFAULTS)
    if company_id is not None:
        try:
            for row in CompanySetting.objects.filter(company_id=company_id):
                if row.section in fresh:
                    fresh[row.section].update({k: v for k, v in (row.value or {}).items() if k in fresh[row.section]})
        except Exception:  # table missing (before migrate) or DB unavailable: fall back to defaults
            pass
    _cache[company_id] = (time.monotonic(), fresh)
    return fresh


def get(section: str, company_id: int | None = None) -> dict[str, Any]:
    return _load(resolve_company(company_id))[section]


def all_settings(company_id: int | None = None) -> dict[str, Any]:
    return {k: deepcopy(v) for k, v in _load(resolve_company(company_id)).items()}


def save(section: str, value: dict[str, Any], company_id: int, actor_id: int | None = None) -> dict[str, Any]:
    """Validate, persist and cache one section for one company. Raises SettingsError on bad input (TypeError when
    the value is not an object)."""
    clean = _validate(section, value)
    row = CompanySetting.objects.filter(company_id=company_id, section=section).first()
    created = row is None
    if created:
        row = CompanySetting(company_id=company_id, section=section)
    row.value = clean
    stamp(row, actor_id, created=created)
    row.save()
    return _load(company_id, force=True)[section]


def reset(section: str, company_id: int) -> dict[str, Any]:
    CompanySetting.objects.filter(company_id=company_id, section=section).delete()
    return _load(company_id, force=True)[section]


def invalidate() -> None:
    """Force a reload on next access (used by tests and imports)."""
    _cache.clear()
