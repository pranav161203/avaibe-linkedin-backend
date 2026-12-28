"""The News page: news about the company's topics and market, from outside news sources (apps/news/services.py).
Every signed-in member of a company may read it; what "your market" means comes from the company's market profile."""

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.news import services as news_service
from apps.news.serializers import NewsQuerySerializer
from apps.workspace.services import market
from common.params import validate


@api_view(["GET"])
def news_topics(request):
    return Response(news_service.topics(market.profile(request.user.company_id)))


@api_view(["GET"])
def news(request):
    q = validate(NewsQuerySerializer, request.query_params.dict())
    return Response(news_service.latest(q["topic"], q["scope"], market.profile(request.user.company_id)))
