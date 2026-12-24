"""Request and response shapes for the Claude features (apps/ai/views.py): ideas, trends, post assistant, chat,
compare."""

from datetime import timezone

from rest_framework import serializers

from common.constants.ai import ANALYSE_PARTS, POST_CHAT_MAX_MESSAGES
from common.constants.posts import CHECKPOINT_HOURS, GOALS
from common.serializer_fields import IsoDateTimeField, NullableTextField, RawTextField, choice

# ---- requests


class TrendsSerializer(serializers.Serializer):
    account_id = serializers.IntegerField()


class GenerateSerializer(serializers.Serializer):
    account_id = serializers.IntegerField()
    focus = NullableTextField(300)


class _DraftSerializer(serializers.Serializer):
    """The draft fields both the assistant and the chat read."""

    account_id = serializers.IntegerField()
    format = RawTextField(20)
    topic = NullableTextField(200)
    industry = NullableTextField(200)
    goal = choice(GOALS, required=False, allow_null=True, default=None)


class PostAssistSerializer(_DraftSerializer):
    caption = RawTextField(3500)
    instructions = NullableTextField(500)
    # The parts of the post to review, picked after clicking Analyse
    focus = serializers.ListField(child=choice(ANALYSE_PARTS), min_length=1, max_length=4, default=lambda: ["text"])
    scheduled_at = serializers.DateTimeField(required=False, allow_null=True, default=None, default_timezone=timezone.utc)
    details = serializers.DictField(required=False, default=dict)  # poll question and options, titles (format details)
    # an image, PDF or video is attached to the post (videos aren't sent: the AI can't watch them)
    media_attached = serializers.BooleanField(required=False, default=False)


class ChatMessageSerializer(serializers.Serializer):
    role = choice(["user", "assistant"])
    content = serializers.CharField(min_length=1, max_length=6000, trim_whitespace=False)


class PostChatSerializer(_DraftSerializer):
    caption = RawTextField(3500, required=False, default="")
    messages = ChatMessageSerializer(many=True, required=False, default=list, max_length=POST_CHAT_MAX_MESSAGES)
    web_search = serializers.BooleanField(required=False, default=False)  # look things up on the web first (costs a little more)


class ComparePostsSerializer(serializers.Serializer):
    account_id = serializers.IntegerField()
    post_ids = serializers.ListField(child=serializers.IntegerField(), min_length=2, max_length=4)
    checkpoint = choice([*CHECKPOINT_HOURS, "latest"])  # latest: posts with no common age, each at its newest figures


# ---- responses


class AIRunSerializer(serializers.Serializer):
    id = serializers.ReadOnlyField()
    account_id = serializers.ReadOnlyField()
    focus = serializers.ReadOnlyField()
    status = serializers.ReadOnlyField()
    model = serializers.ReadOnlyField()
    input_tokens = serializers.ReadOnlyField()
    output_tokens = serializers.ReadOnlyField()
    cost_usd = serializers.SerializerMethodField()
    result = serializers.ReadOnlyField()
    error = serializers.ReadOnlyField()
    created_by = serializers.SerializerMethodField()
    created_at = IsoDateTimeField()

    def get_cost_usd(self, r) -> float:
        return float(r.cost_usd)

    def get_created_by(self, r) -> str | None:
        return r.created_by.email if r.created_by_id else None
