"""Self-service sign-up: "Create an account" on the sign-in page.

1. request(): page 1 of sign-up: first name, surname, date of birth, gender, mobile number, email and password.
   The password is checked against the rules and hashed straight away, and a SignupRequest row holds everything
   until the email is confirmed. A single-use link is emailed; only its hash is stored.
2. confirm(): opening the link creates the person (with no company yet) and signs them in. Page 2 then offers
   to add their company, which makes them its super admin (apps.accounts.services.companies.create_for); they can skip
   it and add the company later, or join one by invitation. Before that, nothing exists in `users` or `companies`.

Privacy and abuse:
- The reply to request() is the same whether or not the email already has an account. An existing person gets
  an "you already have an account" email instead of a confirmation link.
- Limits: SIGNUPS_PER_IP requests per network per hour, SIGNUP_EMAILS_PER_HOUR emails per address per hour.
"""

import secrets
import threading
from datetime import timedelta

from django.contrib.auth.hashers import make_password
from django.db import IntegrityError, transaction

from apps.accounts.services import AuthError, emails, ratelimit, tokens
from apps.accounts.services.addresses import require_deliverable
from apps.accounts.services.passwords import check_rules
from common.conf import FRONTEND_URL, SIGNUP_EMAILS_PER_HOUR, SIGNUP_VERIFY_HOURS
from common.timeutil import as_utc, now_utc
from core.models import SignupRequest, User

INVALID = "This confirmation link is invalid or has expired. Create your account again to get a new link."


def _in_background(fn) -> None:
    """Send after the reply, so the reply time doesn't reveal whether the email has an account. Tests replace it."""
    threading.Thread(target=fn, daemon=True).start()


def request(details: dict, email: str, password: str, ip: str = "") -> str | None:
    """Start a sign-up. Returns the confirmation link when a new one was made (callers only show it in local
    development, see common.conf.dev_links), else None. Raises AuthError for problems the person must fix."""
    if ratelimit.blocked(ratelimit.SIGNUP_REQUESTED, ip):
        raise AuthError("ip_locked", "Too many sign-up attempts from this network. Try again later.", status=429)
    ratelimit.record(ratelimit.SIGNUP_REQUESTED, ip)
    tidy()
    email = email.strip().lower()
    require_deliverable(email)
    # too short, missing a letter or number, or like the email or name
    check_rules(password, User(email=email, first_name=details["first_name"], last_name=details["last_name"]))

    # Hashed before anything else, so a known email takes as long to answer as a new one (no timing hint)
    password_hash = make_password(password)
    existing = User.objects.filter(email__iexact=email).first()
    if existing is not None:
        if existing.is_active:
            _in_background(lambda: emails.send_account_exists(existing.email, f"{FRONTEND_URL}/signin", f"{FRONTEND_URL}/forgot-password"))
        return None

    now = now_utc()
    if SignupRequest.objects.filter(email=email, created_at__gte=now - timedelta(hours=1)).count() >= SIGNUP_EMAILS_PER_HOUR:
        return None  # quietly: the earlier emails are still on their way
    # Only the newest link works. Expire (not delete) the older ones, so they still count towards the hourly limit
    SignupRequest.objects.filter(email=email, confirmed_at__isnull=True, expires_at__gt=now).update(expires_at=now)
    raw = secrets.token_urlsafe(32)
    row = SignupRequest.objects.create(
        email=email,
        **details,
        password_hash=password_hash,
        token_hash=tokens.hash_token(raw),
        expires_at=now + timedelta(hours=SIGNUP_VERIFY_HOURS),
    )
    link = f"{FRONTEND_URL}/verify-email?token={raw}"
    _in_background(lambda: emails.send_signup_confirmation(row.email, row.first_name, link, row.expires_at))
    return link


def _usable(row: SignupRequest | None) -> SignupRequest:
    if row is None or as_utc(row.expires_at) <= now_utc():
        raise AuthError("invalid_signup", INVALID, status=410)
    if row.confirmed_at:
        raise AuthError("used_signup", "This email address is already confirmed. Sign in to continue.", status=409)
    return row


def confirm(raw: str, user_agent: str = "") -> tokens.Issued:
    """Create the person from a confirmed sign-up (no company yet), then sign them in."""
    with transaction.atomic():
        row = _usable(SignupRequest.objects.select_for_update().filter(token_hash=tokens.hash_token(raw or "")).first())
        if User.objects.filter(email__iexact=row.email).exists():
            raise AuthError("exists", "An account with this email already exists. Sign in to continue.", status=409)
        try:
            with transaction.atomic():
                user = User(
                    email=row.email,
                    first_name=row.first_name,
                    last_name=row.last_name,
                    date_of_birth=row.date_of_birth,
                    gender=row.gender,
                    gender_custom=row.gender_custom,
                    phone=row.phone,
                )
                user.password = row.password_hash  # already hashed and checked against the rules
                user.save()
                User.objects.filter(id=user.id).update(created_by_id=user.id, updated_by_id=user.id)  # they made it themselves
        except IntegrityError as e:  # the same email was registered at the same moment
            raise AuthError("exists", "An account with this email already exists. Sign in to continue.", status=409) from e
        # The details now live on the user: the request keeps only what tells a second click "already confirmed"
        row.confirmed_at, row.user = now_utc(), user
        row.password_hash, row.first_name, row.last_name = "", "", ""
        row.date_of_birth, row.gender, row.gender_custom, row.phone = None, "", "", ""
        row.save()
        SignupRequest.objects.filter(email=row.email, confirmed_at__isnull=True).exclude(id=row.id).delete()
    return tokens.start_session(user, "password", user_agent)


def tidy() -> None:
    """Delete sign-ups whose link expired over a day ago, confirmed or not (an unconfirmed one holds a password hash)."""
    SignupRequest.objects.filter(expires_at__lt=now_utc() - timedelta(days=1)).delete()
