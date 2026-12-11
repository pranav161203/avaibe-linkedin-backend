"""Limits on repeated attempts, counted in RateEvent:

- per email: wrong passwords for one account (LOGIN_MAX_FAILURES, then a pause of LOGIN_LOCK_MINUTES);
- per network (IP address): failed sign-ins, reset requests and sign-ups, whichever accounts are tried. They catch
  one source trying many accounts, and are generous because a whole office can share one address.

Neither the email nor the address is stored: only a keyed hash, and rows are deleted once their window has passed.
"""

import hashlib
import hmac
from datetime import timedelta

from common.conf import LOGIN_LOCK_MINUTES, LOGIN_MAX_FAILURES, RESET_REQUESTS_PER_IP, SIGNIN_FAILURES_PER_IP, SIGNUPS_PER_IP, jwt_signing_key
from common.timeutil import now_utc
from core.models import RateEvent

SIGNIN_FAILED_EMAIL = "signin_failed_email"  # counted per email
SIGNIN_FAILED = "signin_failed"  # the rest: per IP address
RESET_REQUESTED = "reset_requested"
SIGNUP_REQUESTED = "signup_requested"

# kind -> (how many, within how long)
LIMITS = {
    SIGNIN_FAILED_EMAIL: (LOGIN_MAX_FAILURES, timedelta(minutes=LOGIN_LOCK_MINUTES)),
    SIGNIN_FAILED: (SIGNIN_FAILURES_PER_IP, timedelta(minutes=LOGIN_LOCK_MINUTES)),
    RESET_REQUESTED: (RESET_REQUESTS_PER_IP, timedelta(hours=1)),
    SIGNUP_REQUESTED: (SIGNUPS_PER_IP, timedelta(hours=1)),
}


def _hash(kind: str, value: str) -> str:
    scope = "email" if kind == SIGNIN_FAILED_EMAIL else "ip"
    return hmac.new(jwt_signing_key().encode(), f"{scope}:{value.strip().lower()}".encode(), hashlib.sha256).hexdigest()


def blocked(kind: str, value: str) -> bool:
    """True when this email or address has reached the limit for this kind of attempt. No value: never blocked."""
    if not value:
        return False
    limit, window = LIMITS[kind]
    since = now_utc() - window
    RateEvent.objects.filter(kind=kind, created_at__lt=since).delete()
    return RateEvent.objects.filter(kind=kind, key_hash=_hash(kind, value), created_at__gte=since).count() >= limit


def record(kind: str, value: str) -> None:
    if value:
        RateEvent.objects.create(kind=kind, key_hash=_hash(kind, value))


def clear(kind: str, value: str) -> None:
    """Forget the counted attempts for this email or address (after a correct password, a reset, a deletion)."""
    if value:
        RateEvent.objects.filter(kind=kind, key_hash=_hash(kind, value)).delete()
