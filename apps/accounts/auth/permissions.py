"""Who is using the app, and what they may do.

- Sign-in: email + password or Microsoft Entra ID; both give the same access and refresh tokens (docs/auth.md).
  Every request needs a signed-in person; there is no open or local mode.
- Companies: everyone belongs to exactly one company and only ever sees that company's accounts, posts,
  knowledge and settings. Nobody works across companies in the app.
- Roles: each company has one super admin (companies.super_admin_id, shown as "Owner") and any number of admins.
  Both do the day-to-day work: posts, publishing queue, data, suggestions, leads, knowledge, AI.
  Super admin only: inviting and removing admins, adding and removing LinkedIn pages, company settings and setup, and handing the super admin role to an admin (who then becomes the super admin,
  and the previous one an admin).
- Everything here is enforced on the server; the screens only mirror it.
"""

from rest_framework.exceptions import NotFound, PermissionDenied

from apps.accounts.auth.authentication import CurrentUser
from apps.workspace.services import market
from common.constants.accounts import SHOWN_KINDS
from core.models import Account, Company

SUPERADMIN_ONLY = "Only the company owner can do this"


def require_superadmin(user: CurrentUser) -> None:
    if not user.is_superadmin:
        raise PermissionDenied(SUPERADMIN_ONLY)


# ------------------------------------------------------------------ account access


def default_account_id(user: CurrentUser) -> int | None:
    """The page the app opens on: the company's chosen default, else its first company page. None without a company."""
    if user.company_id is None:
        return None
    qs = Account.objects.filter(company_id=user.company_id, kind__in=SHOWN_KINDS)
    chosen = Company.objects.filter(id=user.company_id).values_list("default_account_id", flat=True).first()
    if chosen and qs.filter(id=chosen).exists():
        return chosen
    return qs.order_by("id").values_list("id", flat=True).first()


def company_account_ids(user: CurrentUser) -> list[int]:
    """Every company page of the person's company (none without a company). Profiles are hidden (SHOWN_KINDS)."""
    if user.company_id is None:
        return []
    return list(Account.objects.filter(company_id=user.company_id, kind__in=SHOWN_KINDS).order_by("id").values_list("id", flat=True))


def allowed_account_ids(user: CurrentUser) -> list[int]:
    if user._accounts is None:
        user._accounts = company_account_ids(user)
    return user._accounts


def check_account(user: CurrentUser, account_id: int) -> None:
    """The person may see this account (it belongs to their company)."""
    if account_id not in allowed_account_ids(user):
        # 404 rather than 403, so people can't probe which accounts exist
        raise NotFound("Account not found")
    market.use_company(user.company_id)


def for_viewer(user: CurrentUser, message: str, superadmin_detail: str | None = None) -> str:
    """Setup details (setting names, server files) are for the super admin only; admins get the plain message."""
    return superadmin_detail if superadmin_detail and user.is_superadmin else message
