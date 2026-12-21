"""The company's Settings sections (market, segments, performance, brand, topics) and the AI service's status."""

from django.urls import path

from apps.workspace.views import settings

urlpatterns = [
    path("settings", settings.get_settings),
    path("settings/ai", settings.ai_status),
    path("settings/<str:section>", settings.save_section),
    path("settings/<str:section>/reset", settings.reset_section),
]
