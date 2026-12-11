"""Claude features: ideas, trends, post help, comparisons and chat."""

from django.urls import path

from apps.ai import views as ai

urlpatterns = [
    path("ai/ideas", ai.ideas),
    path("ai/trends", ai.brand_trends),
    path("ai/post-assist", ai.post_assist),
    path("ai/compare-posts", ai.compare_posts),
    path("ai/post-chat", ai.post_chat),
    path("ai/ideas/<int:run_id>/<int:index>/draft", ai.idea_to_draft),
]
