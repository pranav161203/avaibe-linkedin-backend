"""Sign-in endpoints (/api/v1/auth/...). The rules live in apps/accounts/services; these views only turn results into
cookies and responses. See docs/auth.md.

  GET  me                 who is signed in (also sets the CSRF cookie the app echoes back on writes)
  POST login              email + password -> access and refresh cookies
  POST refresh            refresh cookie -> new access and refresh cookies (rotation)
  POST logout             ends this device's session, clears the cookies
  GET  invitation?token=  what an invitation link is for (email, company) before signing up
  POST signup             accept an invitation: personal details + password -> signed in
  POST register           self-service sign-up (personal details): emails a confirmation link (same reply whatever the email)
  POST register/confirm   confirm the email: creates the person (no company yet) -> signed in
  POST invitations/<id>/accept   a signed-in person without a company joins the one that invited them
  POST password           change your own password (signs out your other devices)
  POST account/delete     delete your own account (a super admin: with the whole company), then sign out
  GET  microsoft          start Microsoft sign-in;  GET callback: Microsoft sends the browser back here
  GET  sessions, DELETE sessions/<id>, POST sessions/sign-out-others   your signed-in devices

A service that refuses raises AuthError, which common.errors turns into the reply (status + message).
"""

from urllib.parse import urlencode

from django.contrib.auth import login as django_login
from django.contrib.auth import logout as django_logout
from django.http import HttpResponseRedirect
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.accounts.auth.authentication import current_from_request, enforce_csrf, user_from_token, without_company
from apps.accounts.auth.client_ip import client_ip
from apps.accounts.auth.cookies import ACCESS_COOKIE, REFRESH_COOKIE, clear_tokens, set_tokens
from apps.accounts.auth.permissions import default_account_id
from apps.accounts.auth.throttling import throttled
from apps.accounts.serializers import (
    DeleteAccountSerializer,
    LoginSerializer,
    PasswordChangeSerializer,
    PasswordResetRequestSerializer,
    PasswordResetSerializer,
    RegisterSerializer,
    SignupSerializer,
    TokenSerializer,
    personal_details,
)
from apps.accounts.services import AuthError, account_deletion, invitations, microsoft, resets, sessions, signin, signups, tokens
from apps.workspace.services import market
from common.conf import FRONTEND_URL, dev_links, email_configured, microsoft_configured, signup_enabled
from common.errors import fail
from common.params import validate
from common.timeutil import as_utc
from core.models import User


def _ua(request) -> str:
    return request.META.get("HTTP_USER_AGENT", "")[:300]


def _public(methods):
    """A DRF view anyone may call (sign-in itself). Writes still need the CSRF header (blocks login CSRF)."""

    def wrap(fn):
        def inner(request, *a, **kw):
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                enforce_csrf(request._request)
            return fn(request, *a, **kw)

        inner.__name__, inner.__doc__ = fn.__name__, fn.__doc__
        return api_view(methods)(authentication_classes([])(permission_classes([AllowAny])(inner)))

    return wrap


# ------------------------------------------------------------------ who is signed in


@ensure_csrf_cookie  # gives the React app the csrftoken cookie it echoes back on writes
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def me(request):
    methods = {
        "password": True,
        "microsoft": microsoft_configured(),
        "password_reset": email_configured() or dev_links(),
        "signup": signup_enabled(),
    }
    user = current_from_request(request._request)
    if user is None:
        return Response({"methods": methods, "user": None})
    row = User.objects.get(id=user.id)
    return Response(
        {
            "methods": methods,
            "user": {
                "id": user.id,
                "email": user.email,
                "name": user.name,
                "first_name": row.first_name,
                "last_name": row.last_name,
                "date_of_birth": row.date_of_birth.isoformat() if row.date_of_birth else None,
                "gender": row.gender,
                "gender_custom": row.gender_custom,
                "phone": row.phone,
                "role": user.role,
                "has_password": row.has_usable_password(),
                "company": {"id": user.company_id, "name": user.company_name} if user.company_id else None,
            },
            # Without a company: the invitations waiting for this email, to accept in the app
            "invitations": (
                [
                    {"id": i.id, "company": i.company.name, "invited_by": i.invited_by.email if i.invited_by_id else None}
                    for i in invitations.for_email(user.email)
                ]
                if user.company_id is None
                else []
            ),
            "default_account_id": default_account_id(user),
            # The company's market profile, resolved (time zone, currency, work days...): every page reads it
            "market": market.profile(user.company_id) if user.company_id else None,
        }
    )


# ------------------------------------------------------------------ password sign-in and tokens


@throttled("auth")
@_public(["POST"])
def login(request):
    body = validate(LoginSerializer, request.data)
    issued = signin.sign_in(body["email"], body["password"], _ua(request), client_ip(request))
    resp = Response({"signed_in": True})
    set_tokens(resp, issued)
    return resp


@_public(["POST"])
def refresh(request):
    try:
        issued = tokens.refresh(request.COOKIES.get(REFRESH_COOKIE, ""))
    except AuthError as e:
        resp = Response({"detail": e.message, "code": e.code}, status=e.status)
        clear_tokens(resp)
        return resp
    resp = Response({"refreshed": True})
    set_tokens(resp, issued)
    return resp


@_public(["POST"])
def logout(request):
    user = user_from_token(request.COOKIES.get(ACCESS_COOKIE))
    if user and user.session_id:
        tokens.revoke_session(user.session_id, "signed_out")
    else:
        tokens.revoke_by_refresh(request.COOKIES.get(REFRESH_COOKIE, ""))
    django_logout(request._request)  # the /admin session, if any
    resp = Response({"signed_out": True})
    clear_tokens(resp)
    return resp


@without_company()
@api_view(["POST"])
def change_password(request):
    me = request.user
    body = validate(PasswordChangeSerializer, request.data)
    user = User.objects.get(id=me.id)
    signin.change_password(user, body["current"], body["new"], keep_session=me.session_id)
    return Response({"changed": True})


@without_company()
@api_view(["POST"])
def delete_account(request):
    body = validate(DeleteAccountSerializer, request.data)
    result = account_deletion.delete_account(request.user.id, body["password"], body["company_name"])
    django_logout(request._request)  # the /admin session, if any
    resp = Response(result)
    clear_tokens(resp)
    return resp


# ------------------------------------------------------------------ signed-in devices


@without_company()
@api_view(["GET"])
def session_list(request):
    me = request.user
    return Response(
        [
            {
                "id": str(s.id),
                "device": sessions.describe_device(s.user_agent),
                "method": s.method,
                "created_at": as_utc(s.created_at).isoformat(),
                "last_used_at": as_utc(s.last_used_at).isoformat(),
                "expires_at": as_utc(s.expires_at).isoformat(),
                "current": str(s.id) == str(me.session_id),
            }
            for s in sessions.active(me.id)
        ]
    )


@without_company()
@api_view(["DELETE"])
def session_detail(request, session_id: str):
    """Sign one device out. Signing out this device is the regular sign-out (it also clears the cookies)."""
    me = request.user
    if session_id == str(me.session_id):
        fail(400, "Use Sign out to end the current session")
    sessions.sign_out_device(me.id, session_id)
    return Response(status=204)


@without_company()
@api_view(["POST"])
def sessions_sign_out_others(request):
    me = request.user
    return Response({"signed_out": sessions.sign_out_others(me.id, me.session_id)})


# ------------------------------------------------------------------ invitations (sign-up)


@_public(["GET"])
def invitation(request):
    inv = invitations.find(request.query_params.get("token", ""))
    return Response({"email": inv.email, "company": inv.company.name})


@throttled("auth")
@_public(["POST"])
def signup(request):
    body = validate(SignupSerializer, request.data)
    user = invitations.accept(body["token"], personal_details(body), body["password"])
    resp = Response({"signed_in": True}, status=201)
    set_tokens(resp, tokens.start_session(user, "password", _ua(request)))
    return resp


# ------------------------------------------------------------------ self-service sign-up


def _with_dev_link(data: dict, link: str | None) -> dict:
    """Local development without a mail server: hand the link to the screen (see common.conf.dev_links)."""
    if link and dev_links():
        data["dev_link"] = link
    return data


def _signup_open():
    if not signup_enabled():
        fail(403, "New accounts can only be created by invitation. Contact your administrator.")


@throttled("auth")
@_public(["POST"])
def register(request):
    """Always the same reply when the details are acceptable, whether or not the email has an account."""
    _signup_open()
    if not (email_configured() or dev_links()):
        fail(400, "Accounts cannot be created right now because email is not set up. Contact the site administrator.")
    body = validate(RegisterSerializer, request.data)
    link = signups.request(personal_details(body), body["email"], body["password"], client_ip(request))
    return Response(_with_dev_link({"requested": True, "email": body["email"]}, link))


@throttled("auth")
@_public(["POST"])
def register_confirm(request):
    _signup_open()
    body = validate(TokenSerializer, request.data)
    issued = signups.confirm(body["token"], _ua(request))
    resp = Response({"signed_in": True}, status=201)
    set_tokens(resp, issued)
    return resp


@without_company()
@api_view(["POST"])
def invitation_accept(request, invitation_id: int):
    """A signed-in person without a company accepts an invitation sent to their email."""
    invitations.accept_signed_in(User.objects.get(id=request.user.id), invitation_id)
    return Response({"joined": True})


# ------------------------------------------------------------------ forgotten password


@throttled("auth")
@_public(["POST"])
def password_reset_request(request):
    """Always the same reply, whether or not the email has an account."""
    if not (email_configured() or dev_links()):
        fail(400, "Password reset by email is not available. Contact your administrator.")
    body = validate(PasswordResetRequestSerializer, request.data)
    link = resets.request(body["email"], client_ip(request))
    return Response(_with_dev_link({"requested": True}, link))


@_public(["GET"])
def password_reset_check(request):
    reset = resets.find(request.query_params.get("token", ""))
    return Response({"email": reset.user.email})


@throttled("auth")
@_public(["POST"])
def password_reset(request):
    body = validate(PasswordResetSerializer, request.data)
    issued = resets.confirm(body["token"], body["password"], _ua(request))
    resp = Response({"signed_in": True})
    set_tokens(resp, issued)
    return resp


# ------------------------------------------------------------------ Microsoft sign-in


def _to_signin(**params: str) -> HttpResponseRedirect:
    return HttpResponseRedirect(f"{FRONTEND_URL}/signin?{urlencode(params)}")


def microsoft_login(request):
    try:
        return HttpResponseRedirect(microsoft.start(request.GET.get("next")))
    except AuthError as e:
        return _to_signin(error=e.code)


def callback(request):
    try:
        user, next_url = microsoft.finish(request.GET.dict())
    except AuthError as e:
        return _to_signin(error=e.code, **({"message": e.message} if e.code == "microsoft" else {}))
    resp = HttpResponseRedirect(next_url or FRONTEND_URL)
    set_tokens(resp, tokens.start_session(user, "microsoft", _ua(request)))
    if next_url:  # the Django admin screens use their own session
        django_login(request, user, backend="apps.accounts.auth.admin_backend.AdminSignInBackend")
    return resp
