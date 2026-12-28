"""The News page."""

from django.urls import path

from apps.news import views as news

urlpatterns = [
    path("news", news.news),
    path("news/topics", news.news_topics),
]
