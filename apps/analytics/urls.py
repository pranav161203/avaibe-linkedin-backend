"""Overview numbers, suggestions, similar posts and due snapshots."""

from django.urls import path

from apps.analytics import views as analytics

urlpatterns = [
    path("analytics/overview", analytics.overview),
    path("analytics/suggestions", analytics.suggestions),
    path("analytics/similar-posts", analytics.similar_posts),
    path("analytics/due-snapshots", analytics.due_snapshots),
]
