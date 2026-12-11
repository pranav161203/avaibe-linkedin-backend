"""Joining an existing company by invitation.

A company's super admin invites admins. The invitation link carries a random
token (shown once, to the person who invited); only its SHA-256 hash is stored. Opening the link lets the invited
person enter their details and a password, which creates their user. Signing in with Microsoft with the invited email
accepts it too. A new invitation for the same email replaces any earlier pending one.
"""

import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction

from apps.accounts.services import AuthError
from apps.accounts.services.addresses import require_deliverable
from apps.accounts.services.passwords import set_password
from apps.accounts.services.tokens import hash_token
from common.conf import INVITATION_DAYS
from common.timeutil import as_utc, now_utc
from core.models import Company, Invitation, User


def pending(company_id: int):
    """Open invitations for a company, newest first."""
    return Invitation.objects.filter(
        company_id=company_id, accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now_utc()
    ).select_related("invited_by")


def create(email: str, company: Company, invited_by: int | None) -> tuple[Invitation, str]:
    """A new admin invitation and its one-time token (put it in the link; it can't be read back later)."""
    email = email.strip().lower()
    require_deliverable(email)
    existing = User.objects.filter(email__iexact=email).first()
    if existing is not None and existing.company_id:
        raise AuthError("exists", "This person already belongs to a company", status=409)
    # Someone with an account but no company accepts in the app (accept_signed_in) instead of signing up
    raw = secrets.token_urlsafe(32)
    with transaction.atomic():
        pending(company.id).filter(email=email).update(revoked_at=now_utc())
        inv = Invitation.objects.create(
            email=email,
            company=company,
            token_hash=hash_token(raw),
            invited_by_id=invited_by,
            expires_at=now_utc() + timedelta(days=INVITATION_DAYS),
        )
    return inv, raw


def renew(inv: Invitation) -> str:
    """A fresh link (and expiry) for an invitation; the old link stops working."""
    if inv.accepted_at:
        raise AuthError("accepted", "This invitation has already been used")
    raw = secrets.token_urlsafe(32)
    inv.token_hash, inv.expires_at, inv.revoked_at = hash_token(raw), now_utc() + timedelta(days=INVITATION_DAYS), None
    inv.emailed_at = None  # an earlier email holds the old link
    inv.save(update_fields=["token_hash", "expires_at", "revoked_at", "emailed_at"])
    return raw


def find(raw: str) -> Invitation:
    """The usable invitation for a link token, or AuthError."""
    inv = Invitation.objects.select_related("company").filter(token_hash=hash_token(raw or "")).first()
    if inv is None or inv.revoked_at:
        raise AuthError("invalid_invite", "This invitation link is invalid. Request a new invitation.", status=404)
    if inv.accepted_at:
        raise AuthError("used_invite", "This invitation has already been used. Sign in to continue.", status=410)
    if as_utc(inv.expires_at) <= now_utc():
        raise AuthError("expired_invite", "This invitation has expired. Request a new invitation.", status=410)
    if not inv.company.is_active:
        raise AuthError("company_disabled", "Access for this company has been suspended.", status=403)
    return inv


def _create_user(inv: Invitation, details: dict, password: str | None) -> User:
    user = User(
        email=inv.email,
        **details,
        company=inv.company,
        created_by_id=inv.invited_by_id,
        updated_by_id=inv.invited_by_id,
    )
    if password is None:
        user.set_unusable_password()  # Microsoft-only until they set one
    else:
        set_password(user, password)
    try:
        with transaction.atomic():
            user.save()
    except IntegrityError as e:  # someone with this email appeared meanwhile
        raise AuthError("exists", "An account with this email already exists. Sign in to continue.", status=409) from e
    inv.accepted_at, inv.accepted_user = now_utc(), user
    inv.save(update_fields=["accepted_at", "accepted_user"])
    return user


def accept(raw: str, details: dict, password: str) -> User:
    """Sign-up from an invitation link: create the user with their details and a password."""
    with transaction.atomic():
        inv = find(raw)
        Invitation.objects.select_for_update().filter(id=inv.id).first()  # one acceptance at a time
        if User.objects.filter(email__iexact=inv.email).exists():
            raise AuthError("exists", "You already have an account. Sign in to accept this invitation.", status=409)
        return _create_user(inv, details, password)


def for_email(email: str):
    """Open invitations for an email, newest first (shown to a signed-in person who has no company yet)."""
    return (
        Invitation.objects.select_related("company", "invited_by")
        .filter(email__iexact=email, accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now_utc(), company__is_active=True)
        .order_by("-created_at")
    )


def accept_signed_in(user: User, invitation_id: int) -> User:
    """A signed-in person without a company accepts an invitation sent to their email: they join as an admin."""
    with transaction.atomic():
        user = User.objects.select_for_update().get(id=user.id)
        if user.company_id:
            raise AuthError("has_company", "You already belong to a company", status=409)
        inv = for_email(user.email).filter(id=invitation_id).select_for_update(of=("self",)).first()
        if inv is None:
            raise AuthError("invalid_invite", "This invitation is no longer valid. Ask for a new one.", status=404)
        user.company = inv.company
        user.updated_by_id = inv.invited_by_id
        user.save(update_fields=["company", "updated_by", "updated_at"])
        inv.accepted_at, inv.accepted_user = now_utc(), user
        inv.save(update_fields=["accepted_at", "accepted_user"])
    return user


def accept_for_microsoft(email: str, first_name: str, last_name: str) -> User | None:
    """Microsoft sign-in by someone with a pending invitation: accept it (no password). None if not invited."""
    inv = (
        Invitation.objects.select_related("company")
        .filter(email__iexact=email, accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now_utc())
        .order_by("-created_at")
        .first()
    )
    if inv is None or not inv.company.is_active:
        return None
    with transaction.atomic():
        return _create_user(inv, {"first_name": first_name, "last_name": last_name}, None)
