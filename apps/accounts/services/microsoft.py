"""Microsoft (Entra ID) sign-in. MSAL does the protocol (apps/accounts/microsoft.py); this decides who gets in:
people with an account, or with a pending invitation (which this accepts). The flow in progress is kept in AuthFlow
for up to FLOW_TTL, so the callback can only finish a sign-in this server started."""

from datetime import timedelta

from apps.accounts import microsoft
from apps.accounts.services import AuthError, invitations
from apps.accounts.services.names import split_name
from common.conf import MS_REDIRECT_URI, microsoft_configured, microsoft_settings
from common.timeutil import as_utc, now_utc
from core.models import AuthFlow, User

FLOW_TTL = timedelta(minutes=10)


def _safe_next(value: str | None) -> str:
    """Only allow returning to the Django admin after sign-in; everything else goes to the app."""
    if value and value.startswith("/admin") and "//" not in value:
        return value
    return ""


def _require_configured() -> None:
    if not microsoft_configured():
        raise AuthError("microsoft_off", "Microsoft sign-in is not available")


def start(next_url: str | None) -> str:
    """Begin a sign-in: the Microsoft address to send the browser to."""
    _require_configured()
    AuthFlow.objects.filter(created_at__lt=now_utc() - FLOW_TTL).delete()
    flow = microsoft.msal_app().initiate_auth_code_flow(microsoft.SCOPES, redirect_uri=MS_REDIRECT_URI)
    flow["_next"] = _safe_next(next_url)
    AuthFlow.objects.create(state=flow["state"], flow=flow, created_at=now_utc())
    return flow["auth_uri"]


def finish(params: dict) -> tuple[User, str]:
    """Microsoft sent the browser back with `params`: the person signing in and where to go next ("" = the app).
    AuthError with a stable code otherwise; code "microsoft" carries Microsoft's own message."""
    _require_configured()
    if params.get("error"):
        raise AuthError("microsoft", params.get("error_description", params["error"])[:300])
    row = AuthFlow.objects.filter(state=params.get("state", "")).first()
    if row is None or row.flow.get("kind") == "linkedin" or as_utc(row.created_at) < now_utc() - FLOW_TTL:
        raise AuthError("expired", "The sign-in took too long. Try again.")
    flow = row.flow
    row.delete()  # single use
    next_url = flow.pop("_next", "")

    try:
        result = microsoft.msal_app().acquire_token_by_auth_code_flow(flow, params)
    except ValueError as e:  # state/nonce mismatch: MSAL rejects tampered or replayed callbacks
        raise AuthError("invalid", "The sign-in could not be verified. Try again.") from e
    if "error" in result:
        raise AuthError("microsoft", str(result.get("error_description", result["error"]))[:300])

    claims = result.get("id_token_claims") or {}
    if claims.get("tid") != microsoft_settings()[0]:
        raise AuthError("tenant", "This Microsoft account belongs to another organisation.")
    return _user_for(claims), next_url


def _user_for(claims: dict) -> User:
    email = (claims.get("email") or claims.get("preferred_username") or "").strip().lower()
    if not email:
        raise AuthError("no_email", "Microsoft did not share an email address.")
    first, last = split_name(claims.get("name"))
    user = User.objects.select_related("company").filter(email__iexact=email).first()
    if user is None:
        user = invitations.accept_for_microsoft(email, first, last)
    if user is None:
        raise AuthError("not_invited", "There is no account for this email.")
    if not user.is_active:
        raise AuthError("disabled", "This account has been disabled.")
    if user.company_id and not user.company.is_active:
        raise AuthError("company_disabled", "Access for this company has been suspended.")
    if first and not user.first_name:  # fill in a name the account doesn't have yet; never overwrite one
        user.first_name, user.last_name = first, last
        user.save(update_fields=["first_name", "last_name", "updated_at"])
    return user
