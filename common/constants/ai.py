"""The Claude features."""

# The parts of a draft the post assistant can review, picked after clicking Analyse
ANALYSE_PARTS = ["text", "visual", "timing", "poll"]

# Messages per chat session about a draft; then start a new one (keeps each request small)
POST_CHAT_MAX_MESSAGES = 20
