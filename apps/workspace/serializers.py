"""What the Settings sections accept (apps/workspace/views/settings.py; checked by services/settings_store.py)."""

import re
from zoneinfo import available_timezones

from rest_framework import serializers

from common.constants.markets import COUNTRIES, CURRENCIES, INDUSTRIES, MAX_TARGET_CITIES, MAX_TARGET_COUNTRIES, MAX_TARGET_INDUSTRIES, MAX_TOPICS

# ---- Settings sections (apps/workspace/services/settings_store.py validates a saved section with these). Unknown
# keys are ignored, as before; the saved value is exactly the fields below with their defaults.


def _clean(items: list[str]) -> list[str]:
    """Trimmed, lower-cased, blanks and repeats dropped."""
    out: list[str] = []
    for s in items:
        s = s.strip().lower()
        if s and s not in out:
            out.append(s)
    return out


def _clean_lines(items: list[str], max_len: int = 400) -> list[str]:
    """Trimmed, blanks and repeats dropped, each at most max_len characters."""
    out: list[str] = []
    for s in items:
        s = s.strip()
        if s and s not in out:
            if len(s) > max_len:
                raise serializers.ValidationError(f"each entry must be {max_len} characters or fewer")
            out.append(s)
    return out


class _Bounded:
    """Number limits with exclusive bounds (gt / lt) as well as inclusive ones (ge / le)."""

    def __init__(self, *, gt=None, ge=None, lt=None, le=None, **kwargs):
        self.bounds = (gt, ge, lt, le)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        v = super().to_internal_value(data)
        gt, ge, lt, le = self.bounds
        for bound, ok, words in (
            (gt, lambda b: v > b, "greater than"),
            (ge, lambda b: v >= b, "greater than or equal to"),
            (lt, lambda b: v < b, "less than"),
            (le, lambda b: v <= b, "less than or equal to"),
        ):
            if bound is not None and not ok(bound):
                raise serializers.ValidationError(f"Input should be {words} {bound}")
        return v


class BoundedIntegerField(_Bounded, serializers.IntegerField):
    pass


class BoundedFloatField(_Bounded, serializers.FloatField):
    pass


def _texts(max_items: int, **kwargs) -> serializers.ListField:
    """A list of plain strings (cleaned by the section's own rules)."""
    return serializers.ListField(child=serializers.CharField(allow_blank=True, trim_whitespace=False), max_length=max_items, **kwargs)


class SegmentsSettingsSerializer(serializers.Serializer):
    decision_seniority = _texts(100)
    decision_titles = _texts(100)
    tech_functions = _texts(100, required=False, default=lambda: ["engineering", "information technology"])
    partner_functions = _texts(100, required=False, default=lambda: ["business development", "consulting"])

    @staticmethod
    def _items(v: list[str]) -> list[str]:
        if any(len(s) > 100 for s in v):
            raise serializers.ValidationError("Each entry must be 100 characters or fewer")
        return _clean(v)

    def validate_decision_seniority(self, v):
        return self._items(v)

    def validate_decision_titles(self, v):
        return self._items(v)

    def validate_tech_functions(self, v):
        return self._items(v)

    def validate_partner_functions(self, v):
        return self._items(v)

    def validate(self, attrs):
        if not attrs["decision_seniority"] and not attrs["decision_titles"]:
            raise serializers.ValidationError("Add at least one decision-maker seniority or job-title keyword")
        return attrs


class PerformanceSettingsSerializer(serializers.Serializer):
    min_history = BoundedIntegerField(ge=3, le=200)
    min_slot_posts = BoundedIntegerField(ge=1, le=50)
    cut_high = BoundedFloatField(gt=0, lt=1)
    cut_above = BoundedFloatField(gt=0, lt=1)
    cut_average = BoundedFloatField(gt=0, lt=1)
    cut_below = BoundedFloatField(gt=0, lt=1)
    trend_threshold = BoundedFloatField(gt=0, le=1)

    def validate(self, attrs):
        if not (attrs["cut_high"] > attrs["cut_above"] > attrs["cut_average"] > attrs["cut_below"]):
            raise serializers.ValidationError("Thresholds must decrease: High performer > Above average > Average > Below average")
        return attrs


class BrandSettingsSerializer(serializers.Serializer):
    company_summary = serializers.CharField(max_length=1500, required=False, default="", allow_blank=True)
    website = serializers.CharField(max_length=300, required=False, default="", allow_blank=True)
    services = _texts(40, required=False, default=list)
    target_segments = _texts(20, required=False, default=list)
    differentiators = _texts(20, required=False, default=list)
    proof_points = _texts(30, required=False, default=list)
    voice = serializers.CharField(max_length=1000, required=False, default="", allow_blank=True)
    always = _texts(20, required=False, default=list)  # rules every post follows, e.g. "End with a question"
    avoid = _texts(30, required=False, default=list)
    example_posts = _texts(5, required=False, default=list)  # posts the team considers just right: the AI's style models
    competitors = _texts(30, required=False, default=list)
    languages = _texts(5, required=False, default=list)

    def validate(self, attrs):
        for name in (
            "services",
            "target_segments",
            "differentiators",
            "proof_points",
            "always",
            "avoid",
            "competitors",
            "languages",
            "example_posts",
        ):
            try:
                attrs[name] = _clean_lines(attrs[name], 3000 if name == "example_posts" else 400)
            except serializers.ValidationError as e:
                raise serializers.ValidationError({name: e.detail}) from None
        return attrs


class TopicSettingsSerializer(serializers.Serializer):
    """keywords: regular expressions matched in the lower-case caption. rule: "opening" wins whenever its keywords
    appear in the opening lines; "fallback" is used only when no other topic matches. covers: other topics' names;
    a caption matching three or more of them is an overview, tagged with this topic."""

    name = serializers.CharField(min_length=1, max_length=80, trim_whitespace=False)
    keywords = _texts(40, min_length=1)
    industry = serializers.CharField(max_length=80, required=False, default="", allow_blank=True, trim_whitespace=False)
    rule = serializers.ChoiceField(choices=["", "opening", "fallback"], required=False, default="", allow_blank=True)
    covers = _texts(20, required=False, default=list)

    def validate_name(self, v):
        return " ".join(v.split())

    def validate_industry(self, v):
        return " ".join(v.split())

    def validate_keywords(self, v):
        out = _clean_lines(v, max_len=200)
        if not out:
            raise serializers.ValidationError("Give each topic at least one keyword")
        for k in out:
            try:
                re.compile(k)
            except re.error as e:
                raise serializers.ValidationError(f"Keyword “{k}” is not valid: {e}") from e
        return out


def _codes(v: list[str], known, what: str) -> list[str]:
    bad = [c for c in v if c not in known]
    if bad:
        raise serializers.ValidationError(f"Unknown {what}: {', '.join(bad)}")
    return v


class MarketSettingsSerializer(serializers.Serializer):
    target_countries = _texts(MAX_TARGET_COUNTRIES, required=False, default=list)
    target_industries = _texts(MAX_TARGET_INDUSTRIES, required=False, default=list)
    target_cities = _texts(MAX_TARGET_CITIES, required=False, default=list)
    holiday_countries = _texts(MAX_TARGET_COUNTRIES, required=False, default=list)
    time_zone = serializers.CharField(max_length=60, required=False, default="", allow_blank=True, trim_whitespace=False)
    currency = serializers.CharField(max_length=3, required=False, default="", allow_blank=True, trim_whitespace=False)
    work_days = serializers.ListField(child=serializers.IntegerField(), max_length=7, required=False, default=list)
    posting_start = BoundedIntegerField(ge=0, le=23, required=False, allow_null=True, default=None)
    posting_end = BoundedIntegerField(ge=1, le=24, required=False, allow_null=True, default=None)
    topics = TopicSettingsSerializer(many=True, required=False, default=list, max_length=MAX_TOPICS)

    def validate_topics(self, v):
        names = [t["name"].lower() for t in v]
        if len(set(names)) != len(names):
            raise serializers.ValidationError("Each topic needs a different name")
        return v

    def _countries(self, v):
        return _codes(list(dict.fromkeys(s.strip().upper() for s in v if s.strip())), COUNTRIES, "country")

    def validate_target_countries(self, v):
        return self._countries(v)

    def validate_holiday_countries(self, v):
        return self._countries(v)

    def validate_target_industries(self, v):
        return _codes(list(dict.fromkeys(s.strip() for s in v if s.strip())), INDUSTRIES, "industry")

    def validate_target_cities(self, v):
        if any(len(s) > 100 for s in v):
            raise serializers.ValidationError("Each city must be 100 characters or fewer")
        return _clean(v)

    def validate_time_zone(self, v):
        v = v.strip()
        if v and v not in available_timezones():
            raise serializers.ValidationError(f"Unknown time zone: {v}")
        return v

    def validate_currency(self, v):
        v = v.strip().upper()
        if v and v not in CURRENCIES:
            raise serializers.ValidationError(f"Unknown currency: {v}")
        return v

    def validate_work_days(self, v):
        if any(d < 0 or d > 6 for d in v):
            raise serializers.ValidationError("Work days run from 0 (Monday) to 6 (Sunday)")
        return sorted(set(v))

    def validate(self, attrs):
        start, end = attrs["posting_start"], attrs["posting_end"]
        if (start is None) != (end is None):
            raise serializers.ValidationError("Set both the first and the last posting hour, or neither")
        if start is not None and end <= start:
            raise serializers.ValidationError("The last posting hour must be after the first")
        return attrs


SETTINGS_SERIALIZERS = {
    "segments": SegmentsSettingsSerializer,
    "performance": PerformanceSettingsSerializer,
    "brand": BrandSettingsSerializer,
    "market": MarketSettingsSerializer,
}
