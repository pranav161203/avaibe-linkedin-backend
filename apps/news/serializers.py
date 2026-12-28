"""What the News page may ask for."""

from common.constants.news import NEWS_SCOPES, NEWS_TOPICS
from common.serializer_fields import StrictSerializer, choice


class NewsQuerySerializer(StrictSerializer):
    topic = choice(NEWS_TOPICS)
    scope = choice(NEWS_SCOPES, required=False, default="world")
