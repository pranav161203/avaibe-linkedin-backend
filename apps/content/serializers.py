"""What the content endpoints accept and return.

Requests (validated with common.params.validate): PostSerializer, SnapshotInSerializer, PostAudienceSerializer
(posts and the rows of the CSV import), PlannedPostInSerializer, MarkPostedSerializer (the publishing queue and the
rows of the Excel plan import).
Responses: SnapshotSerializer, PlannedPostSerializer, and post_out() for a post with its
snapshots and audience (the derived numbers come from apps/analytics/services/metrics.py).
"""

from datetime import timedelta
from typing import Any

from rest_framework import serializers

from apps.analytics.services.metrics import click_rate, engagement_rate, engagements, post_shares, post_summary
from common.constants.posts import AUDIENCE_DIMENSIONS, CHECKPOINT_HOURS, FORMATS, GOALS, METRIC_FIELDS
from common.constants.publishing import (
    AUTO_PUBLISH_LATE_MINUTES,
    CAROUSEL_THEMES,
    MAX_POST_IMAGES,
    MAX_TARGET_VALUES,
    PLANNED_FORMATS,
    POLL_DURATIONS,
)
from common.fields import URL_PATTERN
from common.params import flatten_errors
from common.serializer_fields import IsoDateTimeField, LocalDateTimeField, OptionalTextField, StrictSerializer, SuggestionKeyField, choice
from common.text import normalise_hashtags
from common.timeutil import as_utc, slot_label, to_local
from core.models import PlannedPost, Post, Snapshot


def _optional_local_time() -> LocalDateTimeField:
    return LocalDateTimeField(required=False, allow_null=True, default=None)


def _optional_free_text(**kwargs) -> serializers.CharField:
    """Text kept as typed (not trimmed); missing or null is None."""
    return serializers.CharField(required=False, allow_null=True, allow_blank=True, default=None, trim_whitespace=False, **kwargs)


def _text_list() -> serializers.ListField:
    return serializers.ListField(child=serializers.CharField(allow_blank=True, trim_whitespace=False), required=False, default=list)


class RowError(ValueError):
    """A row of an imported file that doesn't pass its serializer. errors: [{"loc": [...], "msg": "..."}]."""

    def __init__(self, errors: list[dict]):
        self.errors = errors
        super().__init__("; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" if e["loc"] else e["msg"] for e in errors))


def validate_row(serializer_class, data: dict) -> dict:
    """Validate one row of an imported file; RowError (a ValueError) when it doesn't pass."""
    s = serializer_class(data=data)
    if not s.is_valid():
        raise RowError(flatten_errors(s.errors))
    return dict(s.validated_data)


# ---- posts (apps/content/views/posts.py and the CSV import's rows)
class PostSerializer(serializers.Serializer):
    account_id = serializers.IntegerField()
    post_url = OptionalTextField(500)
    linkedin_post_id = OptionalTextField(100)
    author = OptionalTextField(200)
    published_at = LocalDateTimeField()
    # None = keep what is stored (a new post: True). False = only the date is known.
    time_known = serializers.BooleanField(required=False, allow_null=True, default=None)
    format = choice(FORMATS)
    topic = OptionalTextField(200)
    industry = OptionalTextField(200)
    keywords = _text_list()
    hashtags = _text_list()
    caption = _optional_free_text()
    notes = _optional_free_text()

    def validate_hashtags(self, v: list[str]) -> list[str]:
        return normalise_hashtags(v)

    def validate_keywords(self, v: list[str]) -> list[str]:
        return [k.strip() for k in v if k.strip()]


def _count() -> serializers.IntegerField:
    return serializers.IntegerField(required=False, allow_null=True, default=None, min_value=0)


class SnapshotInSerializer(serializers.Serializer):
    captured_at = _optional_local_time()  # now when omitted
    impressions = _count()
    members_reached = _count()
    clicks = _count()
    reactions = _count()
    comments = _count()
    reposts = _count()
    video_views = _count()
    poll_votes = _count()
    newsletter_views = _count()
    newsletter_subscribers = _count()
    followers_gained = _count()
    notes = _optional_free_text()


class AudienceRowSerializer(serializers.Serializer):
    dimension = choice(AUDIENCE_DIMENSIONS)
    value = serializers.CharField(min_length=1, max_length=200)
    pct = serializers.FloatField(min_value=0, max_value=100)


class PostAudienceSerializer(serializers.Serializer):
    captured_at = _optional_local_time()  # now when omitted
    rows = AudienceRowSerializer(many=True)


# ---- the publishing queue (apps/content/views/planner.py and the Excel plan import's rows)
class CarouselSlideSerializer(StrictSerializer):
    headline = serializers.CharField(required=False, default="", allow_blank=True, max_length=120, trim_whitespace=False)
    body = serializers.CharField(required=False, default="", allow_blank=True, max_length=400, trim_whitespace=False)


class PlannedDetailsSerializer(StrictSerializer):
    """Format-specific fields. Only the ones that belong to the post's format are kept (stored_details)."""

    # carousel
    document_title = _optional_free_text(max_length=100)
    # carousel built in the app: the slides and their look (the PDF itself is made in the browser and uploaded as media)
    slides = CarouselSlideSerializer(many=True, required=False, allow_null=True, default=None, max_length=20)
    carousel_theme = choice(CAROUSEL_THEMES, required=False, allow_null=True, default=None)
    carousel_accent = serializers.RegexField(r"^#[0-9a-fA-F]{6}$", required=False, allow_null=True, default=None)
    # video
    subtitles = serializers.BooleanField(required=False, allow_null=True, default=None)
    # article / newsletter
    title = _optional_free_text(max_length=150)
    link = serializers.RegexField(URL_PATTERN, max_length=500, required=False, allow_null=True, default=None)
    # poll (LinkedIn: question up to 140 characters, 2-4 options of up to 30 characters)
    question = _optional_free_text(max_length=140)
    options = serializers.ListField(
        child=serializers.CharField(allow_blank=True, trim_whitespace=False), required=False, allow_null=True, default=None
    )
    duration = choice(POLL_DURATIONS, required=False, allow_null=True, default=None)

    def validate_options(self, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        v = [o.strip() for o in v if o.strip()]
        if not 2 <= len(v) <= 4:
            raise serializers.ValidationError("A poll needs 2 to 4 options")
        if any(len(o) > 30 for o in v):
            raise serializers.ValidationError("Each poll option can be at most 30 characters")
        return v


FORMAT_DETAIL_FIELDS = {
    "text": set(),
    "image": set(),
    "carousel": {"document_title", "slides", "carousel_theme", "carousel_accent"},
    "video": {"subtitles"},
    "article": {"title", "link"},
    "poll": {"question", "options", "duration"},
}


def _target_ids():
    return serializers.ListField(child=serializers.RegexField(r"^\d{1,20}$"), required=False, default=list, max_length=MAX_TARGET_VALUES)


class PlannedPostInSerializer(serializers.Serializer):
    account_id = serializers.IntegerField()
    format = choice(PLANNED_FORMATS, required=False, default="text")
    details = PlannedDetailsSerializer(required=False, default=dict)
    caption = serializers.CharField(min_length=1, max_length=3000, trim_whitespace=False)  # LinkedIn's post text limit
    scheduled_at = _optional_local_time()  # None = no date planned yet
    # Targeted post: LinkedIn ids of the follower countries, industries and seniority levels it is shown to ([] = any)
    target_geos = _target_ids()
    target_industries = _target_ids()
    target_seniorities = _target_ids()
    # Required: what the post aims for (Brand awareness, Leads, Sales or Engagement)
    goal = choice(GOALS)
    topic = OptionalTextField(200)
    industry = OptionalTextField(200)
    keywords = _text_list()
    # The AI idea the post was started from (Suggestions → Create post), so the idea moves to Tracking; not stored
    suggestion_key = SuggestionKeyField(required=False)

    def validate(self, attrs):
        details = attrs.get("details") or {}
        if attrs.get("format") == "poll" and (not details.get("question") or not details.get("options")):
            raise serializers.ValidationError("A poll needs a question and 2 to 4 options")
        return attrs


def planned_fields(data: dict) -> dict[str, Any]:
    """A validated planned post, ready to save: the details keep only the fields that belong to its format, without
    empty values."""
    keep = FORMAT_DETAIL_FIELDS[data["format"]]
    out = {k: v for k, v in data.items() if k != "details"}
    out["details"] = {k: v for k, v in dict(data.get("details") or {}).items() if k in keep and v not in (None, "", [])}
    if "slides" in out["details"]:
        out["details"]["slides"] = [dict(s) for s in out["details"]["slides"]]
    return out


class ImageSlotSerializer(StrictSerializer):
    """One image in the new list: a stored one ({"keep": its id}) or a newly attached file ({"new": its index})."""

    keep = serializers.CharField(required=False, max_length=300)
    new = serializers.IntegerField(required=False, min_value=0, max_value=MAX_POST_IMAGES - 1)
    alt = OptionalTextField(300)

    def validate(self, attrs):
        if ("keep" in attrs) == ("new" in attrs):
            raise serializers.ValidationError("Each image is either kept or new")
        return attrs


class ImagesSerializer(StrictSerializer):
    """POST /planner/{id}/images: the post's images in posting order (an empty list removes them all)."""

    layout = ImageSlotSerializer(many=True, max_length=MAX_POST_IMAGES)


class MarkPostedSerializer(serializers.Serializer):
    post_url = serializers.CharField(min_length=10, max_length=500)


# ---- responses
def _passthrough(cls, names):
    """Add read-only fields that return the attribute exactly as stored."""
    for name in names:
        cls._declared_fields[name] = serializers.ReadOnlyField()
    return cls


class SnapshotSerializer(serializers.Serializer):
    id = serializers.ReadOnlyField()
    post_id = serializers.ReadOnlyField()
    checkpoint = serializers.ReadOnlyField()
    captured_at = IsoDateTimeField()
    engagements = serializers.SerializerMethodField()
    engagement_rate = serializers.SerializerMethodField()
    click_rate = serializers.SerializerMethodField()

    notes = serializers.ReadOnlyField()

    def get_engagements(self, s: Snapshot):
        return engagements(s)

    def get_engagement_rate(self, s: Snapshot):
        return engagement_rate(s)

    def get_click_rate(self, s: Snapshot):
        return click_rate(s)


_passthrough(SnapshotSerializer, METRIC_FIELDS)


def post_out(p: Post) -> dict[str, Any]:
    """A post with its snapshots (in checkpoint order), audience and shares."""
    out = post_summary(p)
    snaps = sorted(p.snapshots, key=lambda s: CHECKPOINT_HOURS[s.checkpoint])
    out["snapshots"] = SnapshotSerializer(snaps, many=True).data
    out["audience"] = [{"dimension": a.dimension, "value": a.value, "pct": a.pct} for a in sorted(p.audience, key=lambda a: (a.dimension, -a.pct))]
    out["audience_captured_at"] = as_utc(max(a.captured_at for a in p.audience)).isoformat() if p.audience else None
    out["shares"] = post_shares(p)
    return out


class PlannedPostSerializer(serializers.Serializer):
    id = serializers.ReadOnlyField()
    ref = serializers.ReadOnlyField()
    account_id = serializers.ReadOnlyField()
    format = serializers.ReadOnlyField()
    details = serializers.SerializerMethodField()
    has_media = serializers.SerializerMethodField()
    media_name = serializers.ReadOnlyField()
    caption = serializers.ReadOnlyField()
    images = serializers.SerializerMethodField()
    target_geos = serializers.SerializerMethodField()
    target_industries = serializers.SerializerMethodField()
    target_seniorities = serializers.SerializerMethodField()
    scheduled_at = IsoDateTimeField()
    scheduled_at_local = serializers.SerializerMethodField()
    scheduled_day_local = serializers.SerializerMethodField()
    scheduled_slot_local = serializers.SerializerMethodField()
    status = serializers.ReadOnlyField()
    goal = serializers.ReadOnlyField()
    topic = serializers.ReadOnlyField()
    industry = serializers.ReadOnlyField()
    keywords = serializers.SerializerMethodField()
    approved_at = IsoDateTimeField()
    auto_publish = serializers.ReadOnlyField()
    # Until then a scheduled post is the app's job; after it, a person has to act (the timer missed it)
    auto_publish_until = serializers.SerializerMethodField()
    publish_error = serializers.SerializerMethodField()
    published_at = IsoDateTimeField()
    linkedin_urn = serializers.ReadOnlyField()
    post_id = serializers.ReadOnlyField()

    @staticmethod
    def _local(p: PlannedPost):
        return to_local(as_utc(p.scheduled_at)) if p.scheduled_at else None

    def get_details(self, p: PlannedPost) -> dict:
        return p.details or {}

    def get_has_media(self, p: PlannedPost) -> bool:
        return bool(p.media_file)

    def get_target_geos(self, p: PlannedPost) -> list[dict]:
        return p.target_geos or []

    def get_target_industries(self, p: PlannedPost) -> list[dict]:
        return p.target_industries or []

    def get_target_seniorities(self, p: PlannedPost) -> list[dict]:
        return p.target_seniorities or []

    def get_images(self, p: PlannedPost) -> list[dict]:
        # The stored name doubles as the image's id: it is random and changes when the file does (safe to cache)
        return [{"id": i["file"], "alt": i.get("alt")} for i in p.images]

    def get_scheduled_at_local(self, p: PlannedPost) -> str | None:
        local = self._local(p)
        return local.strftime("%Y-%m-%d %H:%M") if local else None

    def get_scheduled_day_local(self, p: PlannedPost) -> str | None:
        local = self._local(p)
        return local.strftime("%A") if local else None

    def get_scheduled_slot_local(self, p: PlannedPost) -> str | None:
        local = self._local(p)
        return slot_label(local) if local else None

    def get_keywords(self, p: PlannedPost) -> list:
        return p.keywords or []

    def get_auto_publish_until(self, p: PlannedPost) -> str | None:
        if not (p.scheduled_at and p.auto_publish):
            return None
        return (as_utc(p.scheduled_at) + timedelta(minutes=AUTO_PUBLISH_LATE_MINUTES)).isoformat()

    def get_publish_error(self, p: PlannedPost) -> str | None:
        return p.publish_error or None
