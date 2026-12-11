"""The company's team: its super admin (shown as Owner), its admins, and pending invitations.

- Everyone in the company can see the team.
- Only the super admin invites admins, removes admins, and hands the super admin role to an admin
  ("Transfer ownership"). There is no other role change: the two roles are "the one super admin" and "everyone else".
- Nobody removes themselves, and the super admin can't be removed: they hand over first.
- Removing someone takes them out of the company: they keep their account (and can add their own company or be
  invited elsewhere) but lose access to this company's data at once.
- People join by invitation: inviting someone creates a one-time sign-up link, not an account.
All of this is enforced here, on the server; the Team page only mirrors it."""

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.authentication import CurrentUser
from apps.accounts.auth.permissions import default_account_id, require_superadmin
from apps.accounts.serializers import InvitationSerializer, InviteSerializer, MemberSerializer
from apps.accounts.services import emails, invitations, team
from common.conf import FRONTEND_URL, email_configured
from common.errors import NO_CONTENT, fail
from common.params import validate
from common.timeutil import now_utc
from core.models import Company, Invitation, User


def invitation_out(inv: Invitation, token: str | None = None) -> dict:
    out = dict(InvitationSerializer(inv).data)
    if token:  # only right after creating or renewing: the link can't be shown again later
        out["token"] = token
        out["link"] = _link(token)
    return out


def _link(token: str) -> str:
    return f"{FRONTEND_URL}/signup?token={token}"


def _send(inv: Invitation, token: str, me: CurrentUser) -> dict:
    """Email the new link (when email is set up) and say whether it went, next to the link to copy."""
    sent = emails.send_invitation(inv, _link(token), me.name or me.email)
    out = invitation_out(inv, token)
    out["email_sent"] = sent
    return out


def _company(me: CurrentUser) -> Company:
    return Company.objects.get(id=me.company_id)


@api_view(["GET", "POST"])
def members(request):
    me: CurrentUser = request.user
    company = _company(me)
    if request.method == "GET":
        people = list(User.objects.filter(company=company).select_related("created_by").order_by("email"))
        return Response(
            {
                "company_id": company.id,
                "super_admin_id": company.super_admin_id,
                "admin_ids": [u.id for u in people if u.id != company.super_admin_id],
                "members": MemberSerializer(people, many=True, context={"super_admin_id": company.super_admin_id}).data,
                # Pending invitations: the super admin manages them, so only they see the list
                "invitations": [invitation_out(i) for i in invitations.pending(company.id)] if me.is_superadmin else [],
                "company": {"id": company.id, "name": company.name},
                "default_account_id": default_account_id(me),
                "email_enabled": email_configured(),
            }
        )
    require_superadmin(me)
    body = validate(InviteSerializer, request.data)
    inv, token = invitations.create(body["email"], company, me.id)
    return Response(_send(inv, token, me), status=201)


@api_view(["DELETE"])
def member_detail(request, user_id: int):
    """Remove an admin from the company (see apps.accounts.services.team.remove)."""
    me: CurrentUser = request.user
    require_superadmin(me)
    team.remove(me.company_id, user_id, me.id)
    return Response(status=NO_CONTENT)


@api_view(["POST"])
def transfer_ownership(request, user_id: int):
    """Make an admin the company's super admin; the current one becomes an admin in the same step."""
    me: CurrentUser = request.user
    require_superadmin(me)
    team.transfer_ownership(me.company_id, me.id, user_id)
    return Response({"company_id": me.company_id, "super_admin_id": user_id})


def _invitation(request, invitation_id: int) -> Invitation:
    me: CurrentUser = request.user
    require_superadmin(me)
    inv = (
        Invitation.objects.select_related("invited_by", "company")
        .filter(id=invitation_id, company_id=me.company_id, accepted_at__isnull=True)
        .first()
    )
    if not inv:
        fail(404, "Invitation not found")
    return inv


@api_view(["DELETE"])
def invitation_detail(request, invitation_id: int):
    inv = _invitation(request, invitation_id)
    if not inv.revoked_at:
        inv.revoked_at = now_utc()
        inv.save(update_fields=["revoked_at"])
    return Response(status=NO_CONTENT)


@api_view(["POST"])
def invitation_renew(request, invitation_id: int):
    inv = _invitation(request, invitation_id)
    token = invitations.renew(inv)
    return Response(_send(inv, token, request.user))
