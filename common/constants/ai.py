"""The AI features."""

# The AI services the app can use (AI_PROVIDER). web_search: the service searches the web itself (Claude's web search
# tool); otherwise Trends and chat research read the News page's sources instead.
AI_PROVIDERS = {
    "anthropic": {"label": "Claude (Anthropic)", "web_search": True},
    "openrouter": {"label": "OpenRouter", "web_search": False},
}

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# The parts of a draft the post assistant can review, picked after clicking Analyse
ANALYSE_PARTS = ["text", "visual", "timing", "poll"]

# How long a reasoning model on OpenRouter may think before it answers, in tokens, per feature (None = the model's own
# default; 0 = answer straight away). Thinking was most of the free model's wait: 85-97% of its output, measured
# 2026-12-24 (Ideas thought until it ran out of room). Claude uses `effort` instead.
THINK_TOKENS = {"chat": 256, "analyse": 0, "compare": 1024, "ideas": 0, "trends": 0}

# Messages per chat session about a draft; then start a new one (keeps each request small)
POST_CHAT_MAX_MESSAGES = 20

# Research from the News page's sources (when the AI service can't search the web): articles read per request
NEWS_BRIEF_ARTICLES = 12
NEWS_BRIEF_TREND_ARTICLES = 30
NEWS_BRIEF_IDEA_ARTICLES = 20  # fewer for Content ideas: their prompt is long already, and a longer one made drafts go missing
TREND_LINKEDIN_ARTICLES = 6  # of those, at most this many about LinkedIn itself go first (features, reach, formats)
TREND_SKIP_TOPICS = ("world",)  # world headlines are mostly politics and conflict, which trend ideas leave out anyway
