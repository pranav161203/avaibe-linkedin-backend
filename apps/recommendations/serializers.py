"""Request and response shapes for the team's decisions on suggestions (apps/recommendations/views.py)."""

from rest_framework import serializers

from common.constants.suggestions import DECISION_STATUSES, VERDICTS
from common.serializer_fields import IsoDateTimeField, SuggestionKeyField, choice


class DecisionSerializer(serializers.Serializer):
    account_id = serializers.IntegerField()
    key = SuggestionKeyField()
    status = choice(DECISION_STATUSES, required=False, allow_null=True, default=None)  # None clears the decision (Undo)
    # What the suggestion said, kept in the record when it is implemented or not (the suggestion itself may go)
    title = serializers.CharField(max_length=300, allow_blank=True, trim_whitespace=False, required=False, default="")
    area = serializers.CharField(max_length=30, allow_blank=True, trim_whitespace=False, required=False, default="")


class ShownSuggestionSerializer(serializers.Serializer):
    key = SuggestionKeyField()
    title = serializers.CharField(max_length=300, trim_whitespace=False)
    area = serializers.CharField(max_length=30, allow_blank=True, trim_whitespace=False, required=False, default="")


class CheckSerializer(serializers.Serializer):
    """The suggestions on the page now, for the app to see which were followed or resolved"""

    account_id = serializers.IntegerField()
    items = ShownSuggestionSerializer(many=True, max_length=300)


class VerdictSerializer(serializers.Serializer):
    verdict = choice(VERDICTS, required=False, allow_null=True, default=None)  # None clears it
    note = serializers.CharField(max_length=500, allow_blank=True, trim_whitespace=False, required=False, default="")


class SuggestionDecisionSerializer(serializers.Serializer):
    key = serializers.ReadOnlyField()
    status = serializers.ReadOnlyField()
    until = IsoDateTimeField()
    decided_by = serializers.SerializerMethodField()
    updated_at = IsoDateTimeField()

    def get_decided_by(self, d) -> str | None:
        return d.decided_by.email if d.decided_by_id else None
