"""DRF field types shared by the request serializers, so each rule is written once. The allowed values come from
common/constants; the cleaning rules (email, phone, LinkedIn link, names) are in common/fields.py and reused here."""

from rest_framework import serializers

from common.constants.people import NAME_MAX_LENGTH, PASSWORD_MAX_LENGTH
from common.fields import clean_email, clean_phone, required_linkedin_company_url, required_name
from common.timeutil import as_utc, from_local


class StrictSerializer(serializers.Serializer):
    """Refuses fields it doesn't know (also in nested serializers), so a misspelt field is an error instead of being
    silently ignored."""

    def to_internal_value(self, data):
        if isinstance(data, dict):
            extra = sorted(set(data) - set(self.fields))
            if extra:
                raise serializers.ValidationError({k: ["Extra inputs are not permitted"] for k in extra})
        return super().to_internal_value(data)


def _as_drf(rule):
    """Run a cleaning rule that raises ValueError, as a DRF validation."""

    def run(value):
        try:
            return rule(value)
        except ValueError as e:
            raise serializers.ValidationError(str(e)) from None

    return run


def choice(values, **kwargs) -> serializers.ChoiceField:
    """Exactly one of a constant list from common/constants."""
    return serializers.ChoiceField(choices=list(values), **kwargs)


class EmailField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(min_length=3, max_length=320, **kwargs)

    def to_internal_value(self, data):
        return _as_drf(clean_email)(super().to_internal_value(data))


class PasswordField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(min_length=1, max_length=PASSWORD_MAX_LENGTH, trim_whitespace=False, **kwargs)


class PersonNameField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=NAME_MAX_LENGTH, **kwargs)

    def to_internal_value(self, data):
        return _as_drf(required_name)(super().to_internal_value(data))


class PhoneField(serializers.CharField):
    def to_internal_value(self, data):
        return _as_drf(clean_phone)(super().to_internal_value(data))


class LinkTokenField(serializers.CharField):
    """The token in a single-use emailed link."""

    def __init__(self, **kwargs):
        super().__init__(min_length=10, max_length=200, **kwargs)


class LinkedInCompanyUrlField(serializers.CharField):
    """A LinkedIn company page link that must be given (a missing one gets the same message as an empty one)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("default", "")
        super().__init__(max_length=300, allow_blank=True, **kwargs)

    def run_validation(self, data=serializers.empty):
        # a missing or blank link gets the same "enter the link" message as a wrong one
        value = "" if data in (serializers.empty, None) else super().run_validation(data)
        return _as_drf(required_linkedin_company_url)(value)


class SuggestionKeyField(serializers.RegexField):
    """ "rule:<id>" (page set-up and lead rules use ids like "page:tagline"), "ai:<run>:<index>" (Claude idea),
    "trend:<run>:<index>" (brand trend)."""

    def __init__(self, **kwargs):
        super().__init__(r"^(rule:[\w:.-]+|ai:\d+:\d+|trend:\d+:\d+)$", min_length=1, max_length=120, **kwargs)


class LocalDateTimeField(serializers.DateTimeField):
    """A time without a time-zone offset is read as local time (the company's time zone), returned in UTC."""

    def to_internal_value(self, value):
        dt = super().to_internal_value(value)
        return from_local(dt.replace(tzinfo=None) if self._naive_input(value) else dt)

    @staticmethod
    def _naive_input(value) -> bool:
        s = str(value)
        return not (s.endswith("Z") or "+" in s[10:] or "-" in s[10:])

    def enforce_timezone(self, value):
        return value  # keep what was sent; from_local decides the zone


class OptionalTextField(serializers.CharField):
    """An optional text field: blank becomes None."""

    def __init__(self, max_length: int, **kwargs):
        super().__init__(max_length=max_length, required=False, allow_null=True, allow_blank=True, default=None, **kwargs)

    def run_validation(self, data=serializers.empty):
        value = super().run_validation(data)
        return (value.strip() or None) if isinstance(value, str) else value


class IsoDateTimeField(serializers.Field):
    """A stored time as ISO 8601 in UTC with an explicit offset ("2026-12-01T10:00:00+00:00")."""

    def __init__(self, **kwargs):
        super().__init__(read_only=True, **kwargs)

    def to_representation(self, value):
        return as_utc(value).isoformat()


class RawTextField(serializers.CharField):
    """Text kept exactly as sent (no trimming), like a plain `str`: blank is allowed unless a minimum length is set."""

    def __init__(self, max_length: int, **kwargs):
        kwargs.setdefault("allow_blank", not kwargs.get("min_length"))
        super().__init__(max_length=max_length, trim_whitespace=False, **kwargs)


class NullableTextField(RawTextField):
    """Optional text kept as sent; missing means None. (OptionalTextField also trims and turns blank into None.)"""

    def __init__(self, max_length: int, **kwargs):
        super().__init__(max_length, required=False, allow_null=True, allow_blank=True, default=None, **kwargs)
