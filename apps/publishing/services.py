"""The app posts a planned post on the company page through LinkedIn's Posts API, then tracks it in Data.

Text, image (one image, or 2 to 20 as a multi-image post), link (article) and poll posts. Carousels and videos are still posted by hand and marked as posted.
- Post now: a draft or an approved post; it is approved on the way (Review & post from a suggestion).
- Scheduled: an approved post with auto_publish goes out by itself. The hosting has no scheduler, so an outside timer
  (cron-job.org) calls POST /api/linkedin/scheduled every 5 minutes, which runs publish_due().

Posting is not undone by the app: a post LinkedIn accepted is live. When LinkedIn's answer is lost (a timeout or a
server error), the post may or may not be live, so the app records nothing and says to check the page first. For the
same reason a scheduled post is tried once only: whoever claims it first (the timer or a person pressing Post now)
posts it, and a failed attempt is shown to the team instead of retried.
"""

import logging
import re
from datetime import timedelta

import httpx

from apps.content.services import planner
from apps.content.services.planner import EDITABLE, PlannerError, record_published
from apps.linkedin_client.community_api import LinkedInAPI, LinkedInAPIError
from apps.linkedin_connect.services import usage as linkedin_usage
from apps.linkedin_connect.services.connection import VERSION_RETIRED, LinkedInError, api_for, version_retired
from common.conf import UPLOAD_DIR
from common.constants.linkedin import AUTO, MANUAL, POLL_DURATION_API, POST_SCOPE, PUBLISH, PUBLISH_FORMATS
from common.constants.publishing import AUTO_PUBLISH_LATE_MINUTES, TARGET_KINDS
from common.timeutil import as_utc, now_utc
from core.models import PageConnection, PlannedPost, Post

log = logging.getLogger(__name__)

APP_NOTE = "Posted by the app (Post now)"
SCHEDULED_NOTE = "Posted by the app at its planned time"
MISSED = "The app's timer didn't run at the planned time. Post it now or choose a new time."

# Characters LinkedIn's "little" text format reserves; written as-is they must be escaped with a backslash
_LITTLE = re.compile(r"#(\w+)|([\\|{}@\[\]()<>#*_~])")


def text_to_little(text: str) -> str:
    """A caption → LinkedIn's commentary format: #tag becomes a hashtag, reserved characters are escaped."""

    def one(m: re.Match) -> str:
        if m.group(1):
            return "{hashtag|\\#|" + m.group(1).replace("_", "\\_") + "}"
        return "\\" + m.group(2)

    return _LITTLE.sub(one, text)


def can_post(p: PlannedPost) -> str | None:
    """Why the app can't post this now, or None when it can."""
    if p.status not in EDITABLE:
        return "This post is already published."
    if p.format not in PUBLISH_FORMATS:
        return "Carousels and videos are posted on LinkedIn by hand, then marked as posted."
    conn = PageConnection.objects.filter(account_id=p.account_id).first()
    if conn is None or not p.account.linkedin_urn:
        return "Connect the page to LinkedIn first (Settings → General)."
    if POST_SCOPE not in conn.scopes.split():
        return "The LinkedIn connection doesn't allow posting yet. Connect the page again (Settings → General)."
    if p.format == "image" and not p.images:
        return "Add the image first."
    if p.format == "image" and any(not (UPLOAD_DIR / i["file"]).exists() for i in p.images):
        return "An image file is missing. Remove it and attach it again."
    if p.format == "article" and not (p.details or {}).get("link"):
        return "Add the link first."
    return None


def _upload_image(api: LinkedInAPI, org: str, image: dict) -> dict:
    """Upload one image to LinkedIn; its media entry ({"id": urn, "altText"}) for the post."""
    started, _ = api.post("/rest/images", {"initializeUploadRequest": {"owner": org}}, "action=initializeUpload")
    value = started["value"]
    api.upload(value["uploadUrl"], (UPLOAD_DIR / image["file"]).read_bytes())
    media = {"id": value["image"]}
    if image.get("alt"):
        media["altText"] = image["alt"][:300]
    return media


def _content(api: LinkedInAPI, p: PlannedPost, org: str) -> dict | None:
    d = p.details or {}
    if p.format == "image":
        media = [_upload_image(api, org, i) for i in p.images]
        return {"media": media[0]} if len(media) == 1 else {"multiImage": {"images": media}}
    if p.format == "article":
        article = {"source": d["link"]}
        if d.get("title"):
            article["title"] = d["title"]
        return {"article": article}
    if p.format == "poll":
        return {
            "poll": {
                "question": d["question"],
                "options": [{"text": o} for o in d["options"]],
                "settings": {"duration": POLL_DURATION_API.get(d.get("duration") or "1w", "SEVEN_DAYS")},
            }
        }
    return None


def _targets(p: PlannedPost) -> list[dict]:
    """A targeted post: one target; the values of one kind are alternatives, and every kind chosen applies."""
    entity = {k["api"]: [k["urn"] + t["code"] for t in getattr(p, f)] for f, k in TARGET_KINDS.items() if getattr(p, f)}
    return [entity] if entity else []


def _refused(e: LinkedInAPIError) -> str:
    """LinkedIn's refusal as a message for the team."""
    said = e.body.get("message", "") if isinstance(e.body, dict) else ""
    if version_retired(e):
        return VERSION_RETIRED
    if e.status == 401:
        return "The LinkedIn connection has expired. Connect the page again (Settings → General)."
    if e.status == 403:
        return (
            "LinkedIn refused: the person who connected the page must be its admin or content admin on LinkedIn, "
            "and the connection must allow posting. Connect the page again."
        )
    if e.status == 429:
        return "LinkedIn's daily limit is reached. Try again after midnight UTC."
    return f"LinkedIn refused the post: {said or e.status}"[:300]


def publish(p: PlannedPost, scheduled: bool = False) -> PlannedPost:
    """Post `p` on its company page now and start tracking it. PlannerError (safe to show) when it can't.
    `scheduled`: the timer is posting it and has already claimed it (publish_due)."""
    why = can_post(p)
    if why:
        raise PlannerError(why)
    if p.auto_publish and not scheduled:
        # Post now on a scheduled post: take it from the timer first, so it can't go out twice
        taken = PlannedPost.objects.filter(id=p.id, auto_publish=True, publish_attempted_at__isnull=True).update(auto_publish=False)
        if not taken:
            raise PlannerError("This post is being posted on LinkedIn right now. Refresh in a minute.")
        p.auto_publish = False
    conn = PageConnection.objects.get(account_id=p.account_id)
    org = p.account.linkedin_urn
    try:
        api = api_for(conn)
    except LinkedInError as e:
        raise PlannerError(e.message) from e
    run = linkedin_usage.begin(p.account, PUBLISH, AUTO if scheduled else MANUAL)
    error = ""
    try:
        body = {
            "author": org,
            "commentary": text_to_little(p.caption),
            "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": _targets(p), "thirdPartyDistributionChannels": []},
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        content = _content(api, p, org)
        if content:
            body["content"] = content
        _, urn = api.post("/rest/posts", body)
    except LinkedInAPIError as e:
        error = f"LinkedIn API {e.status}"
        if e.status >= 500:
            raise PlannerError("LinkedIn didn't confirm the post. Check the page on LinkedIn before trying again.", status=502) from e
        raise PlannerError(_refused(e), status=502) from e
    except httpx.HTTPError as e:
        error = type(e).__name__
        raise PlannerError("LinkedIn didn't answer. Check the page on LinkedIn before trying again.", status=502) from e
    finally:
        linkedin_usage.end(run, api, error)
        api.close()
    if not urn:
        log.warning("LinkedIn accepted planned post %s without returning its id", p.id)
        raise PlannerError("LinkedIn accepted the post but didn't return its link. Mark it as posted with the link.", status=502)

    if p.status != "approved":
        p.approved_at = now_utc()
    url = f"https://www.linkedin.com/feed/update/{urn}/"
    return record_published(p, Post.objects.filter(post_url=url).first(), url, urn, urn, SCHEDULED_NOTE if scheduled else APP_NOTE)


def approve(p: PlannedPost, now: bool, auto: bool) -> PlannedPost:
    """Approve; with `auto` the app also posts it by itself at its planned time."""
    if auto:
        why = can_post(p)
        if why:
            raise PlannerError(why)
        if now or not p.scheduled_at or as_utc(p.scheduled_at) <= now_utc():
            raise PlannerError("Choose a time in the future to post it automatically.", status=400)
    p = planner.approve(p, now)
    if auto:
        p.auto_publish = True
        p.save(update_fields=["auto_publish", "updated_at"])
    return p


def _stop(p: PlannedPost, why: str) -> None:
    """A scheduled post that didn't go out: scheduled posting is off and the reason shows on the post."""
    p.auto_publish = False
    p.publish_error = why[:300]
    p.save(update_fields=["auto_publish", "publish_error", "updated_at"])


def publish_due() -> dict[str, int]:
    """Post every scheduled post whose time has come (called by the outside timer). Each is claimed before posting,
    so two overlapping timer calls, or a person pressing Post now, can't post it twice."""
    now = now_utc()
    out = {"posted": 0, "failed": 0, "missed": 0}
    due = PlannedPost.objects.filter(status="approved", auto_publish=True, publish_attempted_at__isnull=True, scheduled_at__lte=now)
    for p in due.select_related("account"):
        claimed = PlannedPost.objects.filter(id=p.id, status="approved", auto_publish=True, publish_attempted_at__isnull=True)
        if not claimed.update(publish_attempted_at=now):
            continue
        p.publish_attempted_at = now
        if as_utc(p.scheduled_at) < now - timedelta(minutes=AUTO_PUBLISH_LATE_MINUTES):
            _stop(p, MISSED)
            out["missed"] += 1
            continue
        try:
            publish(p, scheduled=True)
            out["posted"] += 1
        except PlannerError as e:
            log.warning("Scheduled post %s was not posted: %s", p.id, e)
            _stop(p, str(e))
            out["failed"] += 1
    return out
