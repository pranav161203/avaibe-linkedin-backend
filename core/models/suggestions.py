"""What the team decided about each suggestion (implemented, not implemented, later), and the lasting record of it."""

from django.conf import settings
from django.db import models

from core.models.accounts import Account


class SuggestionDecision(models.Model):
    """The team's current decision on one suggestion or Claude idea, shared by everyone on the account. It decides what
    the Suggestions page shows; old rows are removed so a suggestion can come back (apps/recommendations/services/decisions.py).

    key: "rule:<suggestion id>" for data-driven suggestions, "ai:<run id>:<index>" for Claude ideas,
    "trend:<run id>:<index>" for brand trend ideas.
    status: one of common.constants.suggestions.DECISION_STATUSES ("later" is snoozed until `until`).
    """

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="suggestion_decisions")
    key = models.CharField(max_length=120)
    status = models.CharField(max_length=20)
    until = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", db_column="decided_by"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "suggestion_decisions"
        constraints = [models.UniqueConstraint(fields=["account", "key"], name="uniq_decision_account_key")]

    def __str__(self) -> str:
        return f"{self.account_id} · {self.key} · {self.status}"


class SuggestionRecord(models.Model):
    """The lasting record of a suggestion the team implemented or chose not to: kept after the suggestion itself is
    gone, so the team can see what was done and whether it worked. One row per decision round on a key (a suggestion
    that comes back and is decided again gets a new row).

    before: the page's numbers for the MEASURE_DAYS before the decision (posts, median impressions and engagement
    rate, new followers, page views); the numbers after are worked out when read. verdict: the team's judgement,
    one of common.constants.suggestions.VERDICTS.
    """

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="suggestion_records")
    key = models.CharField(max_length=120)
    title = models.CharField(max_length=300)
    area = models.CharField(max_length=30, blank=True, default="")
    status = models.CharField(max_length=20)
    decided_at = models.DateTimeField()
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", db_column="decided_by"
    )
    before = models.JSONField(default=dict, blank=True)
    verdict = models.CharField(max_length=20, null=True, blank=True)
    note = models.CharField(max_length=500, blank=True, default="")
    verdict_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", db_column="verdict_by"
    )
    verdict_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "suggestion_records"
        indexes = [models.Index(fields=["account", "key"], name="suggestion_record_key")]
        ordering = ["-decided_at"]

    def __str__(self) -> str:
        return f"{self.account_id} · {self.key} · {self.status}"
