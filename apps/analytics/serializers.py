"""Request shapes for analytics (apps/analytics/views.py)."""

from rest_framework import serializers


class SimilarQuerySerializer(serializers.Serializer):
    key = serializers.CharField(min_length=1, max_length=120, trim_whitespace=False)
    text = serializers.CharField(max_length=4000, allow_blank=True, trim_whitespace=False, required=False, default="")
    topic = serializers.CharField(max_length=200, allow_blank=True, trim_whitespace=False, required=False, allow_null=True, default=None)


class SimilarSerializer(serializers.Serializer):
    account_id = serializers.IntegerField()
    queries = SimilarQuerySerializer(many=True, max_length=60)
