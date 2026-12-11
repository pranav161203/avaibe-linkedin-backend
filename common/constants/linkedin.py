"""Fixed values for the connection to LinkedIn's Community Management API."""

from datetime import timedelta

# What the app asks LinkedIn for: read the page's posts and their numbers, read the page's statistics and which pages
# the person manages, and post as the page (Post now). Nothing about members.
POST_SCOPE = "w_organization_social"
SCOPES = ("r_organization_social", "rw_organization_admin", POST_SCOPE)

# Formats the app can post itself (Post now). Carousels and videos are still posted by hand, then marked as posted.
PUBLISH_FORMATS = ("text", "image", "article", "poll")
# The queue's poll lengths, as LinkedIn names them
POLL_DURATION_API = {"1d": "ONE_DAY", "3d": "THREE_DAYS", "1w": "SEVEN_DAYS", "2w": "FOURTEEN_DAYS"}

# Page roles whose holders may read the page's statistics through the API
READ_ROLES = ("ADMINISTRATOR", "ANALYST", "CONTENT_ADMINISTRATOR", "CURATOR")

# LinkedIn's API versions (YYYYMM, LINKEDIN_API_VERSION in common/conf.py) are supported for at least a year after
# release, then refused with HTTP 426. The build fails once the app's version is this many months old, so it is moved
# to a newer one in time (docs/linkedin-api-versions.md).
VERSION_RETIRED_STATUS = 426
VERSION_UPDATE_MONTHS = 10

# A connection attempt must come back from LinkedIn within this time
CONNECT_TTL = timedelta(minutes=10)

# The app syncs a page when someone opens it and the last sync is older than this
SYNC_EVERY = timedelta(hours=6)

# Someone pressing Sync can sync a page at most this often (a failed sync can be retried at once)
MANUAL_SYNC_EVERY = timedelta(hours=1)

# A sync that hasn't finished after this long is treated as stopped (the server restarted mid-way)
SYNC_STALE = timedelta(minutes=15)

# Refresh the access token when it has less than this left
REFRESH_BEFORE = timedelta(days=7)

# Sync status values
SYNC_RUNNING, SYNC_OK, SYNC_FAILED = "running", "ok", "failed"

# ---- Keeping API calls down (LinkedIn limits calls per app and per member per day, reset at midnight UTC; the exact
# limits are on the developer app's Analytics tab, and the API doesn't report what is left).
# A full sync (all posts' numbers, daily page totals, demographics) runs once per UTC day; the others are quick: the
# newest posts and the numbers of posts younger than FRESH_DAYS.
FULL, QUICK, CONNECT, PUBLISH = "full", "quick", "connect", "publish"
FRESH_DAYS = 8
QUICK_POSTS = 20  # newest posts a quick sync lists (one call)
# A full sync stops listing older posts past this age once the page's history is stored (LinkedIn has no numbers for
# posts older than 12 months)
HISTORY_DAYS = 400
# Video views of videos older than FRESH_DAYS are refreshed on one day of the week each (spread over the week)
VIDEO_REFRESH_EVERY_DAYS = 7
# Names for LinkedIn's codes (industries, job functions, seniorities) are fetched again after this; locations never
NAMES_MAX_AGE = timedelta(days=30)
# Automatic syncs stop for the day once the whole app has made this many calls today (manual syncs still run)
AUTO_SYNC_DAILY_CALLS = 500

# Who started a run of calls
AUTO, MANUAL = "auto", "manual"
