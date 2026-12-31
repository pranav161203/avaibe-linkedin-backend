"""Suggestions and Claude ideas."""

# The team's decision on a suggestion: "later" hides it for a while (it stays pending); the others close it and are
# tracked (core.models.SuggestionRecord)
DECISION_STATUSES = ["later", "not_implemented", "implemented"]
TRACKED_STATUSES = ["implemented", "not_implemented"]

# Whether an implemented suggestion worked, as the team judges it after the measuring window
VERDICTS = ["worked", "no_change", "didnt_work"]

# The page's numbers are compared over this many days before and after a suggestion is implemented
MEASURE_DAYS = 30

# How much of the page's own data a suggestion needs. Format and topic suggestions also wait until the page has
# the "min_history" posts set in Settings (default 8), so one strong post cannot pick the winner.
GROUP_MIN_POSTS = 3  # posts a format or topic needs before it is compared at all
HIGH_CONFIDENCE_POSTS = 10  # posts behind a suggestion before it is called high confidence

# A slot, format or topic is a "proven lever" (shown on Content's post ideas) only with this lead over the typical post
LEVER_MIN_LIFT = 0.1

# Posts each 30-day window needs before a drop in reach is flagged: with fewer, one weak post makes a "drop"
DECLINE_MIN_POSTS = 5
