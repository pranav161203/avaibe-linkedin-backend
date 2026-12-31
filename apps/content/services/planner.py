"""The publishing queue: posts planned in the app, approved, then posted: by the app (Post now, or by itself at the
planned time; see apps/publishing/services.py) or on LinkedIn by hand and marked as posted.

    draft -> approved -> published
    Any change to an approved post (text, schedule, files) sends it back to draft: it needs approval again, and
    scheduled posting is turned off until then.
    "Mark as posted" (with the LinkedIn link) records it as a tracked post in Data, under the draft's own ID.

Files: 1 to 20 images (image posts; 2 or more make a multi-image post), or a carousel PDF / video kept for review
before posting. They live in UPLOAD_DIR
under a random name; the row keeps the name.
"""

import re
import uuid
from datetime import datetime

from common.conf import UPLOAD_DIR
from common.constants.publishing import MAX_POST_IMAGES, PLANNED_FORMATS
from common.text import normalise_hashtags
from common.timeutil import as_utc, now_utc
from core.models import PlannedPost, Post

EDITABLE = {"draft", "approved"}
HAND_NOTE = "Posted by hand from the app's publishing queue"
IMAGE_RULE = ({"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif"}, 10 * 1024 * 1024, "a JPG, PNG or GIF image up to 10 MB")
# Files kept for review before posting by hand: format -> (allowed types, max size, label)
MEDIA_RULES = {
    "carousel": ({"application/pdf": ".pdf"}, 100 * 1024 * 1024, "a PDF up to 100 MB"),
    "video": ({"video/mp4": ".mp4", "video/quicktime": ".mov"}, 200 * 1024 * 1024, "an MP4 or MOV video up to 200 MB"),
}


class PlannerError(ValueError):
    """The change isn't allowed in the post's current state, or the input is wrong. `status`: the HTTP status a
    view should answer with (409 for "not now", 400 for bad input)."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def sort_key(p: PlannedPost):
    """Upcoming first (by schedule), then unscheduled drafts, then history newest first."""
    active = p.status != "published"
    when = as_utc(p.scheduled_at or p.published_at or p.created_at)
    return (0 if active else 1, when.timestamp() if active else -when.timestamp())


def _remove_file(name: str | None) -> None:
    if name:
        (UPLOAD_DIR / name).unlink(missing_ok=True)


def _back_to_draft(p: PlannedPost) -> None:
    p.status = "draft"
    p.approved_at = None
    p.auto_publish = False
    p.publish_attempted_at = None
    p.publish_error = ""


def _require_editable(p: PlannedPost, what: str = "edited") -> None:
    if p.status not in EDITABLE:
        raise PlannerError(f"Posts with status '{p.status}' cannot be {what}.")
    if p.auto_publish and p.publish_attempted_at:
        raise PlannerError("This post is being posted on LinkedIn right now. Refresh in a minute.")


def delete(p: PlannedPost) -> None:
    for i in p.images:
        _remove_file(i["file"])
    _remove_file(p.media_file)
    p.delete()


def update(p: PlannedPost, fields: dict) -> PlannedPost:
    _require_editable(p)
    for k, v in fields.items():
        setattr(p, k, v)
    # Files that don't belong to the new format are removed, so they can't be posted by mistake
    if p.format != "image" and p.images:
        for i in p.images:
            _remove_file(i["file"])
        p.images = []
    if p.format not in MEDIA_RULES and p.media_file:
        _remove_file(p.media_file)
        p.media_file = p.media_name = None
    _back_to_draft(p)
    p.save()
    return p


def _store(upload, rule) -> str:
    types, max_bytes, label = rule
    ext = types.get(upload.content_type or "")
    if not ext:
        raise PlannerError(f"Use {label}", status=400)
    if upload.size > max_bytes:
        raise PlannerError(f"The file is too large. Maximum size: {label}", status=400)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"
    with open(UPLOAD_DIR / name, "wb") as f:
        for chunk in upload.chunks():
            f.write(chunk)
    return name


def set_images(p: PlannedPost, layout: list[dict], uploads: list) -> PlannedPost:
    """Set the post's images in one step. `layout` is the new list in posting order, each entry {"keep": a stored
    image's name} or {"new": index into `uploads`}, with its "alt" text. Stored images left out are removed."""
    if p.status not in EDITABLE:
        raise PlannerError("Withdraw approval before changing the images")
    _require_editable(p)
    if layout and p.format != "image":
        raise PlannerError("Images can only be added to image posts", status=400)
    if len(layout) > MAX_POST_IMAGES:
        raise PlannerError(f"A post can have at most {MAX_POST_IMAGES} images", status=400)
    stored = {i["file"] for i in p.images}
    picked = [e["new"] for e in layout if "new" in e]
    if any(e["keep"] not in stored for e in layout if "keep" in e):
        raise PlannerError("The images changed meanwhile. Reload the page and try again.")
    if len(set(picked)) != len(picked) or any(k >= len(uploads) for k in picked):
        raise PlannerError("Attach each new image once", status=422)
    names: dict[int, str] = {}
    try:
        for k in picked:
            names[k] = _store(uploads[k], IMAGE_RULE)
    except PlannerError:
        for name in names.values():
            _remove_file(name)
        raise
    images = [{"file": e["keep"] if "keep" in e else names[e["new"]], "alt": e.get("alt") or None} for e in layout]
    if images == p.images:
        return p
    for name in stored - {i["file"] for i in images}:
        _remove_file(name)
    p.images = images
    _back_to_draft(p)
    p.save()
    return p


def set_media(p: PlannedPost, upload, remove: bool = False) -> PlannedPost:
    """Attach (or replace) the carousel PDF or video, or remove it."""
    if p.status not in EDITABLE:
        raise PlannerError("Withdraw approval before changing the file")
    if not remove and p.format not in MEDIA_RULES:
        raise PlannerError("Files can only be added to carousel and video posts", status=400)
    if not remove and upload is None:
        raise PlannerError("Attach a file", status=422)
    name = None if remove else _store(upload, MEDIA_RULES[p.format])
    _remove_file(p.media_file)
    p.media_file, p.media_name = name, (None if remove else (upload.name or name)[:300])
    _back_to_draft(p)
    p.save()
    return p


def approve(p: PlannedPost, now: bool) -> PlannedPost:
    """Approved = ready to post at its planned time; `now` = it goes out now (the planned time becomes now). Posted by
    hand unless apps.publishing.services.approve turns on scheduled posting."""
    _require_editable(p, "approved")
    if p.scheduled_at and as_utc(p.scheduled_at) <= now_utc() and not now:
        raise PlannerError("The planned time has passed. Select a new time or post it now.", status=400)
    if now:
        p.scheduled_at = now_utc()
    p.status = "approved"
    p.approved_at = now_utc()
    p.auto_publish = False
    p.publish_attempted_at = None
    p.publish_error = ""
    p.save()
    return p


def unapprove(p: PlannedPost) -> PlannedPost:
    if p.status != "approved":
        raise PlannerError(f"Posts with status '{p.status}' are not approved")
    _require_editable(p, "withdrawn")
    _back_to_draft(p)
    p.save()
    return p


def mark_posted(p: PlannedPost, post_url: str) -> PlannedPost:
    """The approved post is on LinkedIn (posted by hand): record it, and start tracking it with the right format and
    the same ID."""
    if p.status != "approved":
        raise PlannerError("Approve the post before marking it as posted")
    _require_editable(p, "marked as posted")
    m = re.search(r"activity[:-](\d{10,})", post_url)
    if "linkedin.com" not in post_url or not m:
        raise PlannerError("Enter the LinkedIn post URL", status=400)
    activity = m.group(1)
    url = f"https://www.linkedin.com/feed/update/urn:li:activity:{activity}"
    # The same post may already be tracked (e.g. from a LinkedIn export): link it instead of adding it twice
    post = Post.objects.filter(post_url=url).first() or Post.objects.filter(account_id=p.account_id, linkedin_post_id=activity).first()
    return record_published(p, post, url, activity, f"urn:li:activity:{activity}", HAND_NOTE)


def record_published(p: PlannedPost, post: Post | None, url: str, post_id: str, urn: str, note: str) -> PlannedPost:
    """The planned post is live on LinkedIn: track it in Data under the draft's own ID (or link the post already
    tracked), and close the planned post."""
    published: datetime = now_utc()
    if post is None:
        post = Post.objects.create(
            ref=p.ref,  # same ID as the draft
            account_id=p.account_id,
            post_url=url,
            linkedin_post_id=post_id,
            author=p.account.name,
            published_at=published,
            format=PLANNED_FORMATS[p.format],
            goal=p.goal,
            topic=p.topic,
            industry=p.industry,
            keywords=p.keywords or [],
            hashtags=normalise_hashtags(re.findall(r"#(\w+)", p.caption)),
            caption=p.caption,
            notes=note,
        )
    elif post.account_id != p.account_id:
        raise PlannerError("This LinkedIn post is already tracked under another account")
    elif post.ref != p.ref:
        # Already tracked (e.g. from a LinkedIn export): it takes the draft's ID, so the post keeps one ID
        post.ref = p.ref
        post.save(update_fields=["ref"])
    p.status = "published"
    p.published_at = post.published_at or published
    p.linkedin_urn = urn
    p.post = post
    p.save()
    return p
