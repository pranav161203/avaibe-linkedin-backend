"""A company page's connection to LinkedIn's Community Management API, and how its data sync is going."""

from django.conf import settings
from django.db import models


class PageConnection(models.Model):
    """The tokens LinkedIn gave when a page admin connected the page (encrypted, common.crypto), and the state of
    the last sync. One per page; disconnecting deletes it. Tokens are never sent to the browser."""

    account = models.OneToOneField("core.Account", on_delete=models.CASCADE, related_name="linkedin_connection")
    access_token_enc = models.TextField()
    expires_at = models.DateTimeField()
    refresh_token_enc = models.TextField(blank=True, default="")
    refresh_expires_at = models.DateTimeField(null=True, blank=True)
    # Who connected it (an app user), by id only
    connected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    connected_at = models.DateTimeField()
    # Pages the LinkedIn member may read, kept until one is chosen: [{"urn", "name"}]
    page_choices = models.JSONField(default=list, blank=True)
    sync_status = models.CharField(max_length=10, blank=True, default="")  # "" | running | ok | failed
    sync_started_at = models.DateTimeField(null=True, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    sync_error = models.CharField(max_length=300, blank=True, default="")
    sync_summary = models.JSONField(default=dict, blank=True)
    # What LinkedIn allowed when the page was connected (space-separated scopes); posting needs w_organization_social
    scopes = models.CharField(max_length=300, blank=True, default="")
    # The last full sync (once per UTC day); the syncs in between are quick
    last_full_sync_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "linkedin_page_connections"


class SyncRun(models.Model):
    """One round of LinkedIn API calls for a page: a full or quick sync, or connecting it. Kept so the app can show
    how many calls it makes against LinkedIn's daily limits (Settings -> LinkedIn), since LinkedIn doesn't report them."""

    account = models.ForeignKey("core.Account", on_delete=models.CASCADE, related_name="linkedin_runs")
    kind = models.CharField(max_length=10)  # full | quick | connect | publish
    trigger = models.CharField(max_length=10)  # auto | manual (Sync now, the command) | connect
    status = models.CharField(max_length=10)  # running | ok | failed
    started_at = models.DateTimeField(db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    calls = models.PositiveIntegerField(default=0)
    by_endpoint = models.JSONField(default=dict, blank=True)  # {"posts": 7, "videoAnalytics": 3, ...}
    throttled = models.PositiveIntegerField(default=0)  # calls LinkedIn refused with 429 (a daily limit reached)
    failed_calls = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "linkedin_sync_runs"
        ordering = ["-started_at"]


class LinkedInName(models.Model):
    """LinkedIn's names for its codes (urn:li:geo:…, industries, job functions, seniorities), kept so each sync doesn't
    fetch the lists again. Shared by every company: they are LinkedIn's public reference data."""

    kind = models.CharField(max_length=20)  # geo | functions | seniorities | industries
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "linkedin_names"
        constraints = [models.UniqueConstraint(fields=["kind", "code"], name="linkedin_name_kind_code")]
