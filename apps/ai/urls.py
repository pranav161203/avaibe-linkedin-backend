"""Claude features: ideas, trends, post help, comparisons and chat."""

from django.urls import path

from apps.ai import views as ai

urlpatterns = [
    path("ai/ideas", ai.ideas),
    path("ai/trends", ai.brand_trends),
    path("ai/post-assist", ai.post_assist),
    path("ai/compare-posts", ai.compare_posts),
    path("ai/runs/<int:run_id>", ai.ai_run),
    path("ai/post-chat", ai.post_chat),
]
