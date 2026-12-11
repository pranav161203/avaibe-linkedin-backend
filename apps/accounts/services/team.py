"""A company's team: removing an admin and handing the super admin role over. The views check that the person asking
is the super admin; the rules about who can be removed or promoted are here."""

from django.db import transaction

from apps.accounts.services import AuthError
from apps.accounts.services.tokens import revoke_user_sessions
from common.timeutil import now_utc
from core.models import Company, User


def member(company_id: int, user_id: int) -> User:
    u = User.objects.select_related("created_by").filter(id=user_id, company_id=company_id).first()
    if not u:
        raise AuthError("not_member", "Member not found", status=404)
    return u


def remove(company_id: int, user_id: int, actor_id: int) -> None:
    """Take an admin out of the company. Their sessions end at once and they no longer see its data; their account
    and what they created stay (created_by keeps pointing at them)."""
    u = member(company_id, user_id)
    if u.id == actor_id:
        raise AuthError("self", "You cannot remove your own account. Transfer ownership first.")
    u.company = None
    u.updated_by_id = actor_id
    u.save(update_fields=["company", "updated_by", "updated_at"])
    revoke_user_sessions(u.id, "removed")


def transfer_ownership(company_id: int, actor_id: int, target_id: int) -> None:
    """Make an admin the company's super admin; the current one (actor) becomes an admin in the same step.
    Only updated_by / updated_at change (on the company and on both people); created_by / created_at never do."""
    target = member(company_id, target_id)
    if target.id == actor_id:
        raise AuthError("self", "You are already the owner")
    if not target.is_active:
        raise AuthError("inactive", "This member's account is deactivated")
    with transaction.atomic():
        company = Company.objects.select_for_update().get(id=company_id)
        if company.super_admin_id != actor_id:  # someone else changed it meanwhile
            raise AuthError("changed", "Ownership has already changed. Refresh the page.", status=409)
        company.super_admin_id, company.updated_by_id = target.id, actor_id
        company.save(update_fields=["super_admin", "updated_by", "updated_at"])
        User.objects.filter(id__in=[actor_id, target.id]).update(updated_by_id=actor_id, updated_at=now_utc())
