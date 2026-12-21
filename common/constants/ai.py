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

# Messages per chat session about a draft; then start a new one (keeps each request small)
POST_CHAT_MAX_MESSAGES = 20

# Research from the News page's sources (when the AI service can't search the web): articles read per request
NEWS_BRIEF_ARTICLES = 12
NEWS_BRIEF_TREND_ARTICLES = 30
