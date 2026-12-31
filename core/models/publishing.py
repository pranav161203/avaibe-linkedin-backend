"""The publishing queue: posts planned in the app, approved, then posted on LinkedIn by hand and marked as posted."""

from django.db import models

from common.constants.posts import GOALS
from common.constants.publishing import PLANNED_STATUSES
from core.models.accounts import Account
from core.models.posts import Post, next_post_ref


class PlannedPost(models.Model):
    """A planned post: draft -> approved (ready, at its planned time) -> published (posted by the app, at once or at
    its planned time, or by hand and marked as posted)."""

    STATUS_CHOICES = [(s, s) for s in PLANNED_STATUSES]

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="planned_items")
    # Readable ID (P-0042), kept when the post is published and tracked in Data
    ref = models.CharField(max_length=20, unique=True, null=True, blank=True)
    # text | image | carousel | video | article | poll. Drafted and approved here; posted by the app (text, image, link,
    # poll) or on LinkedIn by hand and marked as posted. Either way it is then tracked in Data.
    format = models.CharField(max_length=20, default="text", db_index=True)
    caption = models.TextField()
    # Image posts: [{"file": name inside UPLOAD_DIR, "alt": text or None}] in posting order. One image is an image post,
    # 2 to 20 a multi-image post
    images = models.JSONField(default=list, blank=True)
    # Carousel PDF or video file for review before posting by hand (file name inside UPLOAD_DIR)
    media_file = models.CharField(max_length=300, null=True, blank=True)
    media_name = models.CharField(max_length=300, null=True, blank=True)  # original file name, for display
    # Format-specific fields, e.g. poll question/options, article title/link, carousel document title
    details = models.JSONField(default=dict, blank=True)
    # Targeted post: [{"code": LinkedIn id, "name"}] per kind (common/constants/publishing.py TARGET_KINDS), shown in
    # the feed only to followers who match ([] everywhere = everyone). The app sends it when it posts; for posts made by
    # hand it is shown so the poster sets the same.
    target_geos = models.JSONField(default=list, blank=True)
    target_industries = models.JSONField(default=list, blank=True)
    target_seniorities = models.JSONField(default=list, blank=True)
    scheduled_at = models.DateTimeField(null=True, blank=True, db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft", db_index=True)
    # What the post aims for: required on Create post (older drafts may be empty until edited)
    goal = models.CharField(max_length=20, choices=list(GOALS.items()), null=True, blank=True)
    topic = models.CharField(max_length=200, null=True, blank=True)
    industry = models.CharField(max_length=200, null=True, blank=True)
    keywords = models.JSONField(default=list, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    # Scheduled posting (text, image, link, poll on a connected page): the app posts it at scheduled_at. Tried once
    # only (publish_attempted_at), so a lost LinkedIn answer can never post it twice; publish_error says why it didn't go.
    auto_publish = models.BooleanField(default=False)
    publish_attempted_at = models.DateTimeField(null=True, blank=True)
    publish_error = models.CharField(max_length=300, blank=True, default="")
    published_at = models.DateTimeField(null=True, blank=True)
    linkedin_urn = models.CharField(max_length=200, null=True, blank=True)  # urn:li:activity:<id>, once marked as posted
    post = models.ForeignKey(Post, on_delete=models.SET_NULL, null=True, blank=True, related_name="planned_items")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "planned_posts"

    def __str__(self) -> str:
        return f"{self.status}: {self.caption[:40]}"

    def save(self, *args, **kwargs):
        if not self.ref:
            self.ref = next_post_ref()
        super().save(*args, **kwargs)
