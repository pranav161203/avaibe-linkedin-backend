"""Leads: request and response serializers. Older leads may keep a founder source; new ones can't
(common.constants.leads.FOUNDER_SOURCES, checked in apps/leads/services.py)."""

from decimal import Decimal

from rest_framework import serializers

from apps.leads import services as lead_service
from common.constants.leads import LEAD_SOURCES, LEAD_STAGES
from common.serializer_fields import IsoDateTimeField, NullableTextField, StrictSerializer, choice
from common.timeutil import as_utc, to_local
from core.models import Lead


def _optional(field_class, **kwargs):
    return field_class(required=False, allow_null=True, default=None, **kwargs)


class LeadInSerializer(StrictSerializer):
    account_id = serializers.IntegerField()
    received_on = serializers.DateField()
    source = choice(LEAD_SOURCES)
    post_id = _optional(serializers.IntegerField)
    company = serializers.CharField(min_length=1, max_length=200, trim_whitespace=False)
    industry = NullableTextField(120)
    in_target_market = _optional(serializers.BooleanField)
    role = NullableTextField(120)
    decision_maker = _optional(serializers.BooleanField)
    service = NullableTextField(120)
    stage = choice(LEAD_STAGES, required=False, default="new")
    value = _optional(serializers.DecimalField, max_digits=None, decimal_places=None, min_value=Decimal(0), max_value=Decimal("999999999999"))
    closed_on = _optional(serializers.DateField)
    notes = NullableTextField(2000)
    how_heard = NullableTextField(300)
    utm_source = NullableTextField(100)
    utm_medium = NullableTextField(100)
    utm_campaign = NullableTextField(100)
    replied_at = _optional(serializers.DateTimeField)
    qualified = _optional(serializers.BooleanField)  # None = use the default rule (a decision-maker in the target market)


class LeadSerializer(serializers.ModelSerializer):
    account_id = serializers.IntegerField(read_only=True)
    post_id = serializers.IntegerField(read_only=True)
    received_on = serializers.DateField()
    post_title = serializers.SerializerMethodField()
    post_topic = serializers.SerializerMethodField()
    post_format = serializers.SerializerMethodField()
    post_date = serializers.SerializerMethodField()
    value = serializers.SerializerMethodField()
    replied_at = IsoDateTimeField()
    is_qualified = serializers.SerializerMethodField()
    updated_at = IsoDateTimeField()

    class Meta:
        model = Lead
        fields = [
            "id", "account_id", "received_on", "source", "post_id", "post_title", "post_topic", "post_format",
            "post_date", "company", "industry", "in_target_market", "role", "decision_maker", "service", "stage",
            "value", "closed_on", "notes", "how_heard", "utm_source", "utm_medium", "utm_campaign", "replied_at",
            "qualified", "is_qualified", "updated_at",
        ]  # fmt: skip

    def get_post_title(self, x: Lead):
        return lead_service.post_title(x.post)

    def get_post_topic(self, x: Lead):
        return x.post.topic if x.post else None

    def get_post_format(self, x: Lead):
        return x.post.format if x.post else None

    def get_post_date(self, x: Lead):
        return to_local(as_utc(x.post.published_at)).date().isoformat() if x.post else None

    def get_value(self, x: Lead):
        return float(x.value) if x.value is not None else None

    def get_is_qualified(self, x: Lead):
        return lead_service.is_qualified(x)
