"""Connecting a page to LinkedIn: request serializers."""

from rest_framework import serializers

from common.serializer_fields import StrictSerializer


class ChoosePageSerializer(StrictSerializer):
    """Which of the LinkedIn member's pages is this account's."""

    urn = serializers.RegexField(r"^urn:li:organization:\d+$")


class SyncSerializer(StrictSerializer):
    # True when the app opens: sync only if the last attempt is older than SYNC_EVERY
    only_if_due = serializers.BooleanField(required=False, default=False)
