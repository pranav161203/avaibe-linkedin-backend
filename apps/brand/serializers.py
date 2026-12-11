"""What the Brand screen sends and gets back: the company knowledge base and each page's shared documents
(checklist, competitors)."""

from rest_framework import serializers

from apps.brand.services import knowledge
from common.constants.accounts import COMPETITOR_SEGMENTS
from common.fields import URL_PATTERN
from common.serializer_fields import IsoDateTimeField, NullableTextField, RawTextField, StrictSerializer, choice
from core.models import KnowledgeSource


# ---- the company knowledge base
class KnowledgeInSerializer(StrictSerializer):
    title = serializers.CharField(min_length=1, max_length=200, trim_whitespace=False)
    # the service checks the 200,000-character limit after cleaning
    content = serializers.CharField(min_length=1, max_length=210_000, trim_whitespace=False)
    # empty = applies to every account
    account_ids = serializers.ListField(child=serializers.IntegerField(), max_length=50, required=False, default=list)


class KnowledgeSourceSerializer(serializers.Serializer):
    """A knowledge source. Context: "counted" (the rows carry their chunk count as .n, saves a query) and "full" (add
    the content and its section count)."""

    id = serializers.ReadOnlyField()
    title = serializers.ReadOnlyField()
    kind = serializers.ReadOnlyField()
    file_name = serializers.ReadOnlyField()
    chars = serializers.ReadOnlyField()
    chunks = serializers.SerializerMethodField()
    account_ids = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    updated_by = serializers.SerializerMethodField()
    created_at = IsoDateTimeField()
    updated_at = IsoDateTimeField()

    def get_chunks(self, s: KnowledgeSource) -> int:
        n = getattr(s, "n", None) if self.context.get("counted") else None
        return n if n is not None else s.chunk_items.count()

    def get_account_ids(self, s: KnowledgeSource) -> list[int]:
        return sorted(a.id for a in s.accounts.all())

    def get_created_by(self, s: KnowledgeSource) -> str | None:
        return s.created_by.email if s.created_by_id else None

    def get_updated_by(self, s: KnowledgeSource) -> str | None:
        return s.updated_by.email if s.updated_by_id else None

    def to_representation(self, s: KnowledgeSource) -> dict:
        out = super().to_representation(s)
        if self.context.get("full"):
            out["content"] = s.content
            out["sections"] = knowledge.section_count(s.content)
        return out


# ---- shared documents


class ChecklistItemSerializer(StrictSerializer):
    done = serializers.BooleanField(required=False, default=False)
    note = NullableTextField(300)


class PageChecklistSerializer(StrictSerializer):
    """Ticks and notes, keyed by the item ids the page shows (the item wording lives in the app)."""

    items = serializers.DictField(child=ChecklistItemSerializer(), required=False, default=dict)

    def validate_items(self, value):
        if len(value) > 60:
            raise serializers.ValidationError("Dictionary should have at most 60 items")
        return value


class CompetitorSerializer(StrictSerializer):
    """Public, observed facts kept apart from the company's own interpretation."""

    id = serializers.RegexField(r"^[A-Za-z0-9_-]{1,40}$")
    name = RawTextField(120, min_length=1)
    segment = choice(COMPETITOR_SEGMENTS, required=False, default="other")
    website = serializers.RegexField(URL_PATTERN, max_length=300, required=False, allow_null=True, default=None)
    linkedin_url = serializers.RegexField(URL_PATTERN, max_length=300, required=False, allow_null=True, default=None)
    # Observed (public)
    followers = serializers.IntegerField(min_value=0, max_value=100_000_000, required=False, allow_null=True, default=None)
    posts_per_week = serializers.FloatField(min_value=0, max_value=100, required=False, allow_null=True, default=None)
    topics = NullableTextField(400)
    positioning = NullableTextField(600)
    # Interpretation (ours)
    strengths = NullableTextField(600)
    opportunity = NullableTextField(600)
    checked_on = serializers.DateField(required=False, allow_null=True, default=None)


class CompetitorsSerializer(StrictSerializer):
    competitors = CompetitorSerializer(many=True, required=False, default=list, max_length=40)


# The document kinds the API accepts, and the serializer each is checked against
KINDS: dict[str, type[serializers.Serializer]] = {"page_checklist": PageChecklistSerializer, "competitors": CompetitorsSerializer}
