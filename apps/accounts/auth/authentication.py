"""Who is making the request: the access-token cookie. Plugged into DRF in settings. There is no way in without
signing in: every API call needs a real person's session.

Each API call: read the avaibe_access cookie, check the JWT signature and expiry, then load its session, user and
company from the database (one query). A revoked session, a turned-off user or a paused company is refused at once,
even if the token itself hasn't expired. Writes also need the CSRF header (the cookie is sent automatically by the
browser, so this blocks forged cross-site requests).
"""

from dataclasses import dataclass, field

from rest_framework.authentication import BaseAuthentication, CSRFCheck
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.accounts.auth.cookies import ACCESS_COOKIE
from apps.accounts.services import AuthError, tokens
from apps.workspace.services import market


@dataclass
class CurrentUser:
    id: int
    email: str
    name: str | None
    role: str | None  # "superadmin" or "admin" (from companies.super_admin_id, read on every request); None = no company yet
    company_id: int | None
    company_name: str | None
    session_id: str | None = None
    _accounts: list[int] | None = field(default=None, repr=False)

    is_authenticated = True  # for DRF

    @property
    def pk(self) -> int:  # DRF's throttling counts signed-in requests per user.pk
        return self.id

    @property
    def is_superadmin(self) -> bool:
        return self.role == "superadmin"

    @classmethod
    def from_user(cls, u, session_id: str | None = None) -> "CurrentUser":
        return cls(
            id=u.id,
            email=u.email,
            name=u.name,
            role=u.role,
            company_id=u.company_id,
            company_name=u.company.name if u.company_id else None,
            session_id=session_id,
        )


def user_from_token(token: str | None) -> CurrentUser | None:
    if not token:
        return None
    try:
        user_id, sid = tokens.read_access(token)
    except AuthError:
        return None
    session = tokens.active_session(user_id, sid)
    return CurrentUser.from_user(session.user, str(session.id)) if session else None


def current_from_request(request) -> CurrentUser | None:
    """For plain Django views (not DRF)."""
    return user_from_token(request.COOKIES.get(ACCESS_COOKIE))


def enforce_csrf(request) -> None:
    """The same check Django's middleware does, for DRF views (DRF turns the middleware off for its views)."""
    check = CSRFCheck(lambda req: None)
    check.process_request(request)
    reason = check.process_view(request, None, (), {})
    if reason:
        raise PermissionDenied(f"CSRF failed: {reason}")


class AppAuthentication(BaseAuthentication):
    """DRF authentication: the access-token cookie, with CSRF enforced."""

    def authenticate(self, request):
        user = user_from_token(request.COOKIES.get(ACCESS_COOKIE))
        if user is None:
            return None  # 401: the app then tries /api/v1/auth/refresh once
        enforce_csrf(request._request)
        market.use_company(user.company_id)
        return (user, None)

    def authenticate_header(self, request):
        return "Cookie"  # makes DRF answer 401 (not 403) when nobody is signed in


def without_company(*, reads_only: bool = False):
    """Let a signed-in person who has no company yet (they skipped that step of sign-up) use this DRF view: their own
    sign-in details, adding a company, accepting an invitation, and the (empty) page list the app loads everywhere.
    reads_only: only GET. Every other view answers 403 "Add your company first" to them. Put it above @api_view."""

    def mark(view):
        view.cls.without_company = "reads" if reads_only else "all"
        return view

    return mark


class IsSignedIn(BasePermission):
    message = "Please sign in"

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not isinstance(user, CurrentUser):
            return False
        if user.company_id is None:
            allowed = getattr(view, "without_company", None)
            if not (allowed == "all" or (allowed == "reads" and request.method in SAFE_METHODS)):
                self.message = "Add your company first"
                return False
        return True
