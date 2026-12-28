"""Application configuration read from the environment (server/.env is loaded by config/settings/base.py).
Everything in core reads its settings from here, never from os.environ directly."""

import os
from pathlib import Path

from django.conf import settings

BASE_DIR: Path = settings.BASE_DIR

# ---- LinkedIn's API (Community Management API: company page analytics). LINKEDIN_API_BASE is the real API by
# default, or the local mock (dev_tools/mock_linkedin) in development. Versions (YYYYMM) are retired about a year after
# release: how to move to a newer one is in docs/linkedin-api-versions.md (a test fails when this one gets old).
LINKEDIN_API_BASE = os.getenv("LINKEDIN_API_BASE", "https://api.linkedin.com")
LINKEDIN_API_VERSION = os.getenv("LINKEDIN_API_VERSION", "202611")

# Where the browser is sent after sign-in flows
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173").strip().rstrip("/")  # a slash at the end would double in every link

# ---- Connecting a company page to LinkedIn (OAuth on the developer app that has the Community Management API).
# The redirect URL must be listed on the developer app's Auth tab; it goes through the site's /api proxy.
# LINKEDIN_AUTH_BASE is LinkedIn's sign-in site, or the mock's in development.
LINKEDIN_AUTH_BASE = os.getenv("LINKEDIN_AUTH_BASE", "https://www.linkedin.com")
LINKEDIN_REDIRECT_URI = os.getenv("LINKEDIN_REDIRECT_URI", f"{FRONTEND_URL}/api/linkedin/callback")


def scheduler_token() -> str:
    """The shared secret the outside timer (cron-job.org) sends to POST /api/linkedin/scheduled; empty = that address
    is off and nothing is posted at its planned time. Read live so tests can switch it."""
    return os.getenv("SCHEDULER_TOKEN", "").strip()


def linkedin_settings() -> tuple[str, str, str]:
    """(client id, client secret, token encryption key). Read live so tests can switch them."""
    return os.getenv("LINKEDIN_CLIENT_ID", ""), os.getenv("LINKEDIN_CLIENT_SECRET", ""), os.getenv("TOKEN_ENCRYPTION_KEY", "")


def linkedin_configured() -> bool:
    return all(linkedin_settings())


UPLOAD_DIR = BASE_DIR / "uploads"

# ---- Microsoft sign-in (Entra ID): offered on the sign-in page once MS_TENANT_ID, MS_CLIENT_ID and MS_CLIENT_SECRET
# are all set (see microsoft_settings). The redirect URI must match one on the Entra app registration; in development
# it goes through the Vite proxy.
MS_REDIRECT_URI = os.getenv("MS_REDIRECT_URI", "http://localhost:5173/api/auth/callback")

# ---- The AI features (apps/ai/llm.py). AI_PROVIDER picks the service: "anthropic" (Claude: ANTHROPIC_API_KEY and
# CLAUDE_MODEL) or "openrouter" (OpenRouter: AI_API_KEY and AI_MODEL, e.g. a free ":free" model). Keys stay server-side.
AI_PROVIDER = os.getenv("AI_PROVIDER", "anthropic").strip().lower()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_MODEL = os.getenv("AI_MODEL", "").strip()
# Requests a day the AI service allows the whole site, shown as "left today" (the service doesn't report it). Empty:
# 50 for an OpenRouter ":free" model (its free tier; 1000 once the account has bought $10 of credits), else no limit.
AI_DAILY_REQUESTS = os.getenv("AI_DAILY_REQUESTS", "").strip()


def news_keys() -> dict[str, str]:
    """The News page's API keys; a source with no key is off (the RSS feeds need none). Server-side only. GNews's free
    plan is for development and testing: leave GNEWS_API_KEY empty on the live site unless the plan is paid. Read live
    so tests can switch them."""
    return {name: os.getenv(f"{name.upper()}_API_KEY", "").strip() for name in ("newsdata", "gnews", "currents", "apitube")}


def signup_enabled() -> bool:
    """Self-service sign-up is offered (read live so tests can switch it). On unless SIGNUP_ENABLED=false."""
    return os.getenv("SIGNUP_ENABLED", "true").strip().lower() not in ("0", "false", "no")


def dev_links() -> bool:
    """Local development without a mail server: the confirmation and reset links are returned to the screen
    instead of emailed, so the flows can be tried. Never in production (DEBUG is always off there)."""
    return bool(settings.DEBUG) and not email_configured()


def email_configured() -> bool:
    """Emails (sign-up, invitations, password reset) are sent when a way to send (Brevo's API or an SMTP server) and a
    sender address are set (see config/settings/base.py)."""
    return bool((settings.BREVO_API_KEY or settings.EMAIL_HOST) and settings.DEFAULT_FROM_EMAIL)


def microsoft_settings() -> tuple[str, str, str]:
    """(tenant id, client id, client secret). Read live so tests can switch them per run."""
    return os.getenv("MS_TENANT_ID", ""), os.getenv("MS_CLIENT_ID", ""), os.getenv("MS_CLIENT_SECRET", "")


def microsoft_configured() -> bool:
    return all(microsoft_settings())


# ---- Sign-in tokens (see docs/auth.md)
# Access token: a signed JWT that proves who is asking. Short-lived, never stored.
ACCESS_TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))
# Refresh token: renews the access token; rotated on every use. A session ends after this many days at most.
REFRESH_TOKEN_DAYS = int(os.getenv("REFRESH_TOKEN_DAYS", "7"))
INVITATION_DAYS = int(os.getenv("INVITATION_DAYS", "7"))
# Password reset links: minutes until they expire, and how many one person can request per hour
PASSWORD_RESET_MINUTES = int(os.getenv("PASSWORD_RESET_MINUTES", "60"))
PASSWORD_RESET_PER_HOUR = int(os.getenv("PASSWORD_RESET_PER_HOUR", "3"))
# Self-service sign-up ("Create an account" on the sign-in page): the person's account, after the email is confirmed.
# SIGNUP_ENABLED=false hides it, leaving invitations as the only way in.
SIGNUP_VERIFY_HOURS = int(os.getenv("SIGNUP_VERIFY_HOURS", "24"))
SIGNUP_EMAILS_PER_HOUR = int(os.getenv("SIGNUP_EMAILS_PER_HOUR", "3"))
# Password sign-in: after this many wrong passwords for one email in the window, wait until the window passes
LOGIN_MAX_FAILURES = int(os.getenv("LOGIN_MAX_FAILURES", "5"))
LOGIN_LOCK_MINUTES = int(os.getenv("LOGIN_LOCK_MINUTES", "15"))
# Limits per network (IP address), whichever accounts are tried: failed sign-ins per LOGIN_LOCK_MINUTES, and
# password reset requests per hour. Generous, because a whole office can share one address.
SIGNIN_FAILURES_PER_IP = int(os.getenv("SIGNIN_FAILURES_PER_IP", "20"))
RESET_REQUESTS_PER_IP = int(os.getenv("RESET_REQUESTS_PER_IP", "10"))
SIGNUPS_PER_IP = int(os.getenv("SIGNUPS_PER_IP", "10"))  # sign-up requests per network per hour
# How many proxies in front of the app add themselves to X-Forwarded-For (hosted: 4, see render.yaml). 0 = use the
# direct address.
# Too low and every visitor looks like the proxy (one shared limit); too high and visitors can fake their address.
TRUSTED_PROXY_COUNT = int(os.getenv("TRUSTED_PROXY_COUNT", "0"))


def jwt_signing_key() -> str:
    """JWT_SIGNING_KEY if set; otherwise a key derived from DJANGO_SECRET_KEY (so it's never the secret itself).
    Changing it signs everyone out within ACCESS_TOKEN_MINUTES."""
    key = os.getenv("JWT_SIGNING_KEY", "")
    if key:
        return key
    import hashlib
    import hmac

    return hmac.new(settings.SECRET_KEY.encode(), b"avaibe-jwt-access-v1", hashlib.sha256).hexdigest()
