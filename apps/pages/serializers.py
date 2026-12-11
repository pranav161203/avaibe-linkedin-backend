"""Pages (the LinkedIn company pages a company tracks): request and response serializers. The pages' shared
documents (checklist, competitors) are in apps/brand/serializers.py."""

from rest_framework import serializers

from common.constants.accounts import SHOWN_KINDS
from common.serializer_fields import LinkedInCompanyUrlField, RawTextField, choice
from core.models import Account

# ---- pages


class PageInSerializer(serializers.Serializer):
    """Adding a LinkedIn page. Only company pages can be added (SHOWN_KINDS), each with its LinkedIn link."""

    name = RawTextField(200, min_length=1)
    kind = choice(SHOWN_KINDS, required=False, default="company")
    linkedin_url = LinkedInCompanyUrlField()
    is_test = serializers.BooleanField(required=False, default=False)


class PageEditSerializer(serializers.Serializer):
    """Changing a page: its name and LinkedIn link (both required)."""

    name = RawTextField(200, min_length=1)
    linkedin_url = LinkedInCompanyUrlField()


class PageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = ["id", "name", "kind", "linkedin_url", "is_test"]
