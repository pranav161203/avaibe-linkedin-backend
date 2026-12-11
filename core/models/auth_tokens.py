"""Sign-in state, kept apart from the users and companies tables.

- AuthSession: one signed-in device/browser. Revoking it signs that device out.
- RefreshToken: the long-lived token that renews the short-lived access token. Rotated on every use; only a
  SHA-256 hash is stored, so a database leak can't be replayed as a sign-in.
- Invitation: a one-time sign-up link for a person a company's super admin invited (hash stored, not the link).
- SignupRequest: a self-service sign-up waiting for its email to be confirmed (hash of the link stored).
- RateEvent: counted attempts (wrong passwords per email, requests per network), hashed, to slow down guessing.
- AuthFlow: an in-progress Microsoft sign-in (state, nonce, PKCE verifier) or LinkedIn page connection, used once by
  its callback.

Access tokens are signed JWTs (apps.accounts.services.tokens) and are never stored: they expire after a few minutes,
and every request also checks that their session is still active.
"""

import uuid

from django.conf import settings
from django.db import models


class AuthSession(models.Model):
    """One sign-in on one device. The access token carries its id (`sid`), so ending it takes effect at once."""

    METHODS = [("password", "Email and password"), ("microsoft", "Microsoft")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="auth_sessions")
    method = models.CharField(max_length=20, choices=METHODS)
    user_agent = models.CharField(max_length=300, blank=True, default="")  # to show "Chrome on Windows" in a list
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(auto_now_add=True)
    # Absolute end: after this the person signs in again, however active they were
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    # signed_out | signed_out_remotely | password_changed | token_reuse | user_disabled | removed | company_deleted
    revoked_reason = models.CharField(max_length=30, blank=True, default="")

    class Meta:
        db_table = "auth_sessions"
        indexes = [models.Index(fields=["user", "revoked_at"], name="auth_sess_user_active")]


class RefreshToken(models.Model):
    """A refresh token. Each use marks it used and issues the next one in the same session. A used token that
    comes back means it was copied, so the whole session is revoked (refresh-token reuse detection)."""

    session = models.ForeignKey(AuthSession, on_delete=models.CASCADE, related_name="refresh_tokens")
    token_hash = models.CharField(max_length=64, unique=True)  # SHA-256 hex of the random token
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "auth_refresh_tokens"


class Invitation(models.Model):
    """An invitation to join a company as an admin (sent by its super admin). Accepting it creates the user.
    The link holds a random token; only its hash is stored here."""

    email = models.EmailField(max_length=320)
    company = models.ForeignKey("core.Company", on_delete=models.CASCADE, related_name="invitations")
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", db_column="invited_by"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", db_column="accepted_user_id"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    # Last time the link was sent by email (null: shared by hand, or email not configured)
    emailed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "auth_invitations"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["email"], name="auth_inv_email")]


class PasswordReset(models.Model):
    """A "forgot password" link: single use, short-lived. Only its hash is stored. Requesting a new one, or using
    one, removes the person's other unused links."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    token_hash = models.CharField(max_length=64, unique=True)  # SHA-256 hex of the random token
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "auth_password_resets"
        indexes = [models.Index(fields=["user", "created_at"], name="auth_reset_user_created")]


class SignupRequest(models.Model):
    """Someone filled in "Create an account" (their personal details) and hasn't opened the confirmation link yet.
    Nothing is added to `users` until they do, so unconfirmed or mistyped addresses never become accounts and can't
    block the real owner of an email from signing up. Only the link's hash and the password's hash are kept.
    The company comes afterwards, in the app (or never, if they only join one by invitation)."""

    email = models.EmailField(max_length=320)
    first_name = models.CharField(max_length=100, default="")
    last_name = models.CharField(max_length=100, default="")
    date_of_birth = models.DateField(null=True)
    gender = models.CharField(max_length=20, default="")
    gender_custom = models.CharField(max_length=50, blank=True, default="")
    phone = models.CharField(max_length=20, default="")
    # Argon2id hash made when the form was sent (same hasher as users.password); the plain password is never kept
    password_hash = models.CharField(max_length=256)
    token_hash = models.CharField(max_length=64, unique=True)  # SHA-256 hex of the random token in the link
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # The account the confirmation created
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        db_table = "auth_signup_requests"
        indexes = [models.Index(fields=["email", "created_at"], name="auth_signup_email_created")]


class RateEvent(models.Model):
    """One counted attempt, for the limits in apps/accounts/services/ratelimit.py: a wrong password for an email, or a
    failed sign-in, reset request or sign-up from a network. Neither the email nor the IP address is stored: only a
    keyed hash, and rows are deleted once their window has passed."""

    kind = models.CharField(max_length=30)  # signin_failed_email | signin_failed | reset_requested | signup_requested
    key_hash = models.CharField(max_length=64)  # HMAC-SHA256 of the email or IP address with a server-side key
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "auth_rate_events"
        indexes = [models.Index(fields=["kind", "key_hash", "created_at"], name="auth_rate_kind_key_time")]


class AuthFlow(models.Model):
    """In-progress Microsoft sign-in (state, nonce, PKCE verifier) or LinkedIn page connection ({"kind": "linkedin"}),
    consumed once by its callback."""

    state = models.CharField(max_length=128, primary_key=True)
    flow = models.JSONField()
    created_at = models.DateTimeField()

    class Meta:
        db_table = "auth_flows"
