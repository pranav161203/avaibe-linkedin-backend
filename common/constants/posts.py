"""Tracked posts and page data."""

# "untagged": imported from a LinkedIn export that didn't say what kind of post it was (LinkedIn only labels articles
# and videos). Someone should open the post and pick the real format.
FORMATS = ["image", "carousel", "video", "poll", "newsletter", "text", "untagged"]

# What a post aims for (required when creating one)
GOALS = {"brand": "Brand awareness", "sales": "Sales", "engagement": "Engagement"}

# Hours after publishing at which a performance snapshot is taken
CHECKPOINT_HOURS = {"1h": 1, "6h": 6, "24h": 24, "48h": 48, "7d": 168}

# The numbers a snapshot holds (entered by hand, imported, or synced)
METRIC_FIELDS = [
    "impressions",
    "members_reached",
    "clicks",
    "reactions",
    "comments",
    "reposts",
    "video_views",
    "poll_votes",
    "newsletter_views",
    "newsletter_subscribers",
    "followers_gained",
]

# Who saw a post or follows / visits the page, as LinkedIn breaks it down
AUDIENCE_DIMENSIONS = ["location", "industry", "seniority", "job_title", "job_function", "company_size", "company"]

# A page's totals per day (page_daily)
PAGE_DAILY_FIELDS = [
    "impressions",
    "unique_impressions",
    "clicks",
    "reactions",
    "comments",
    "reposts",
    "page_views",
    "unique_visitors",
    "new_followers",
]
