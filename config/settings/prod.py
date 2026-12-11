"""Production (gunicorn on Render, or the Docker image). Fails at start-up if a required value is missing,
rather than running with an unsafe default."""

import os

import dj_database_url

from config.settings.base import *  # noqa: F403
from config.settings.base import env_bool, env_list, env_required

DEBUG = False
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECRET_KEY = env_required("DJANGO_SECRET_KEY")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS") or [env_required("ALLOWED_HOSTS")]
DATABASES = {
    "default": dj_database_url.parse(
        env_required("DATABASE_URL").replace("postgresql+psycopg://", "postgresql://"), conn_max_age=60, conn_health_checks=True
    )
}

# HTTPS: the host (Render) terminates TLS. Cookies are HTTPS-only unless COOKIE_SECURE=false is set on purpose.
COOKIE_SECURE = env_bool("COOKIE_SECURE", True)
SESSION_COOKIE_SECURE = COOKIE_SECURE
CSRF_COOKIE_SECURE = COOKIE_SECURE
# Browsers use HTTPS only for this host for a year (the API is never served over plain HTTP). Subdomains are left
# out until the final domain is settled; SECURE_HSTS_SECONDS=0 turns it off.
SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", str(60 * 60 * 24 * 365)))
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)

# Render (and any load balancer in front) redirects HTTP to HTTPS before requests reach Django
SILENCED_SYSTEM_CHECKS = ["security.W008"]

# Sign-up, invitations and password resets are emailed, with links back to the app. Without these the site would
# start but nobody could create an account or reset a password, so production refuses to start instead.
_frontend = env_required("FRONTEND_URL")
if COOKIE_SECURE and not _frontend.startswith("https://"):
    raise RuntimeError("FRONTEND_URL must start with https:// (the links in emails open the app)")
if not (os.getenv("BREVO_API_KEY") or os.getenv("EMAIL_HOST")):
    raise RuntimeError("Set BREVO_API_KEY (email over HTTPS) or EMAIL_HOST (SMTP): the app must be able to send email")
env_required("DEFAULT_FROM_EMAIL")
