"""Deleting: your own account (Profile → Delete account), your company (Settings → General), or one LinkedIn page.
All permanent.

- An admin, or someone without a company: their user row and sign-in state are deleted. What they created (posts,
  leads, settings...) stays with the company; its created_by / updated_by become empty (SET_NULL).
- The company's super admin: the whole company goes with them, whoever else is in it: its LinkedIn pages and
  everything under them (posts, snapshots, leads, publishing queue, AI runs, competitor notes), knowledge, settings
  and invitations, plus uploaded post images, carousel PDFs and videos on disk. The other members keep their own
  accounts, without a company, and are signed out at once. To keep the company, they transfer ownership first.

Deleting the company (super admin) is the same as above, but the super admin keeps their own account and can add a
new company or accept an invitation.

Removing a page deletes it and everything under it (posts and their numbers, leads, publishing queue, AI runs,
competitor notes, LinkedIn connection). A company keeps at least one page.

Confirmation: the current password (for people who only use Microsoft sign-in: their email), and for a super admin
also the company's name, so it can't happen by a slip.
"""

import logging

from django.db import transaction

from apps.accounts.services import AuthError, ratelimit
from apps.accounts.services.tokens import revoke_user_sessions
from common.conf import UPLOAD_DIR
from common.constants.accounts import SHOWN_KINDS
from core.models import Account, Company, PlannedPost, SignupRequest, User

log = logging.getLogger("auth")


def check_confirmation(user: User, password: str, company_name: str = "") -> None:
    if user.has_usable_password():
        if not user.check_password(password or ""):
            raise AuthError("wrong_password", "The password is incorrect.", status=400)
    elif (password or "").strip().lower() != user.email.lower():
        raise AuthError("wrong_confirmation", "Type your email address to confirm.", status=400)
    if user.role == "superadmin" and (company_name or "").strip().lower() != user.company.name.strip().lower():
        raise AuthError("wrong_company", f"Type the company name, {user.company.name}, to confirm.", status=400)


def _uploads(accounts) -> list[str]:
    """Files on disk under these pages' planned posts: images, carousel PDFs and videos."""
    rows = PlannedPost.objects.filter(account__in=accounts).values_list("images", "media_file")
    return [f for images, media in rows for f in [*(i["file"] for i in images), media] if f]


def _remove_files(names: list[str]) -> None:
    """After the commit: a failed delete must not leave rows pointing at missing files."""
    for name in names:
        try:
            (UPLOAD_DIR / name).unlink(missing_ok=True)
        except OSError as e:
            log.warning("Uploaded image not removed (%s)", type(e).__name__)


def _remove_company(company_id: int, keep_user_id: int) -> tuple[str, list[str], list[int]]:
    """Inside a transaction: the company and everything in it. Returns (its name, files to remove after the commit,
    the other members to sign out)."""
    company = Company.objects.select_for_update().get(id=company_id)
    accounts = Account.objects.filter(company=company)
    files = _uploads(accounts)
    others = list(User.objects.filter(company=company).exclude(id=keep_user_id).values_list("id", flat=True))
    # Everyone leaves the company first (users.company is PROTECT), then the company and its data go
    User.objects.filter(company=company).update(company=None)
    Company.objects.filter(id=company.id).update(super_admin=None, default_account=None)
    accounts.delete()  # posts, snapshots, publishing queue, AI runs, docs, LinkedIn connection: CASCADE
    company.delete()  # knowledge, settings, invitations: CASCADE
    return company.name, files, others


def delete_account(user_id: int, password: str, company_name: str = "") -> dict:
    """Delete the person (and, for a super admin, their company). Returns what was deleted, for the reply."""
    user = User.objects.select_related("company").get(id=user_id)
    check_confirmation(user, password, company_name)

    deleted_company = None
    files: list[str] = []
    others: list[int] = []
    with transaction.atomic():
        if user.role == "superadmin":
            deleted_company, files, others = _remove_company(user.company_id, user.id)
        ratelimit.clear(ratelimit.SIGNIN_FAILED_EMAIL, user.email)
        SignupRequest.objects.filter(email__iexact=user.email).delete()
        User.objects.filter(id=user.id).delete()  # sessions, refresh tokens, reset links: CASCADE

    for uid in others:
        revoke_user_sessions(uid, "company_deleted")
    _remove_files(files)
    log.info("Account %s deleted%s", user_id, f" with company {deleted_company!r}" if deleted_company else "")
    return {"deleted": True, "company_deleted": deleted_company, "members_removed": len(others)}


def delete_company(user_id: int, password: str, company_name: str) -> dict:
    """The super admin deletes their company and keeps their own account (signed in, without a company)."""
    user = User.objects.select_related("company").get(id=user_id)
    if user.role != "superadmin":
        raise AuthError("not_owner", "Only the company's owner can delete it.", status=403)
    check_confirmation(user, password, company_name)
    with transaction.atomic():
        name, files, others = _remove_company(user.company_id, user.id)
    for uid in others:
        revoke_user_sessions(uid, "company_deleted")
    _remove_files(files)
    log.info("Company %r deleted by its owner", name)
    return {"company_deleted": name, "members_removed": len(others)}


def remove_page(company_id: int, account_id: int) -> None:
    """Remove one of the company's LinkedIn pages and everything under it. The last page stays."""
    with transaction.atomic():
        company = Company.objects.select_for_update().get(id=company_id)
        pages = Account.objects.filter(company=company, kind__in=SHOWN_KINDS)
        page = pages.filter(id=account_id).first()
        if page is None:
            raise AuthError("not_found", "Page not found.", status=404)
        rest = pages.exclude(id=page.id).order_by("id")
        if not rest.exists():
            raise AuthError("last_page", "A company needs at least one LinkedIn page. Add another page first.", status=409)
        files = _uploads([page])
        if company.default_account_id == page.id:
            Company.objects.filter(id=company.id).update(default_account=rest.first())
        page.delete()
    _remove_files(files)
