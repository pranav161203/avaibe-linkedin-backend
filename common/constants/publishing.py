"""The publishing queue (planned posts)."""

# draft -> approved (ready to post at its planned time) -> published (marked as posted)
PLANNED_STATUSES = ["draft", "approved", "published"]

# Formats in the publishing queue, and the tracking format each becomes once posted
PLANNED_FORMATS = {"text": "text", "image": "image", "carousel": "carousel", "video": "video", "article": "newsletter", "poll": "poll"}

# Images on one image post: LinkedIn's multi-image post takes 2 to 20; one image is an ordinary image post
MAX_POST_IMAGES = 20

# Targeted posts: shown in the feed only to the page's followers in chosen countries. LinkedIn refuses a target whose
# audience is 300 members or fewer, so the editor warns below that.
TARGET_MIN_MEMBERS = 300
MAX_TARGET_COUNTRIES = 10

# The look of a carousel built in the app
CAROUSEL_THEMES = ["brand", "dark", "light"]

# How long a LinkedIn poll stays open
POLL_DURATIONS = ["1d", "3d", "1w", "2w"]

# Scheduled posting: an approved post set to post automatically goes out when the outside timer next calls the API
# (every 5 minutes). If the timer was down and the post is later than this, it is not sent: the team decides again.
AUTO_PUBLISH_LATE_MINUTES = 30
