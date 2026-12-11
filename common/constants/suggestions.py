"""Suggestions and Claude ideas."""

# The team's decision on a suggestion: "later" hides it for a while (it stays pending); the others close it and are
# tracked (core.models.SuggestionRecord)
DECISION_STATUSES = ["later", "not_implemented", "implemented"]
TRACKED_STATUSES = ["implemented", "not_implemented"]

# Whether an implemented suggestion worked, as the team judges it after the measuring window
VERDICTS = ["worked", "no_change", "didnt_work"]

# The page's numbers are compared over this many days before and after a suggestion is implemented
MEASURE_DAYS = 30

# How much of the page's own data a suggestion needs. Format, topic and CTA suggestions also wait until the page has
# the "min_history" posts set in Settings (default 8), so one strong post cannot pick the winner.
GROUP_MIN_POSTS = 3  # posts a format, topic or CTA needs before it is compared at all
HIGH_CONFIDENCE_POSTS = 10  # posts behind a suggestion before it is called high confidence
