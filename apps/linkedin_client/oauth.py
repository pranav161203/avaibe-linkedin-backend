"""LinkedIn's OAuth 2.0 (3-legged) for the Community Management API: the sign-in address, and swapping a code or a
refresh token for tokens. LINKEDIN_AUTH_BASE is www.linkedin.com, or the mock in development (dev_tools/mock_linkedin).
https://learn.microsoft.com/linkedin/shared/authentication/authorization-code-flow"""

from urllib.parse import urlencode

import httpx

from common.conf import LINKEDIN_AUTH_BASE, LINKEDIN_REDIRECT_URI, linkedin_settings
from common.constants.linkedin import SCOPES


class LinkedInAuthError(Exception):
    """LinkedIn refused: `code` is LinkedIn's error code (e.g. invalid_grant), `message` its description."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def authorize_url(state: str) -> str:
    client_id = linkedin_settings()[0]
    query = {"response_type": "code", "client_id": client_id, "redirect_uri": LINKEDIN_REDIRECT_URI, "state": state, "scope": " ".join(SCOPES)}
    return f"{LINKEDIN_AUTH_BASE.rstrip('/')}/oauth/v2/authorization?{urlencode(query)}"


def _token(form: dict, http: httpx.Client | None = None) -> dict:
    client_id, secret, _ = linkedin_settings()
    client = http or httpx.Client(timeout=30)
    try:
        r = client.post(f"{LINKEDIN_AUTH_BASE.rstrip('/')}/oauth/v2/accessToken", data={**form, "client_id": client_id, "client_secret": secret})
    except httpx.HTTPError as e:
        raise LinkedInAuthError("unreachable", "LinkedIn could not be reached") from e
    finally:
        if http is None:
            client.close()
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400 or "access_token" not in body:
        raise LinkedInAuthError(str(body.get("error", r.status_code)), str(body.get("error_description", ""))[:300])
    return body


def exchange_code(code: str, http: httpx.Client | None = None) -> dict:
    """The code LinkedIn sent back → {access_token, expires_in, refresh_token?, refresh_token_expires_in?, scope}."""
    return _token({"grant_type": "authorization_code", "code": code, "redirect_uri": LINKEDIN_REDIRECT_URI}, http)


def refresh(refresh_token: str, http: httpx.Client | None = None) -> dict:
    """A new access token (and refresh token) from the refresh token."""
    return _token({"grant_type": "refresh_token", "refresh_token": refresh_token}, http)


def introspect(token: str, http: httpx.Client | None = None) -> dict:
    """What LinkedIn knows about a token: {active, status, expires_at (epoch seconds), scope, ...}."""
    client_id, secret, _ = linkedin_settings()
    client = http or httpx.Client(timeout=30)
    try:
        r = client.post(
            f"{LINKEDIN_AUTH_BASE.rstrip('/')}/oauth/v2/introspectToken", data={"client_id": client_id, "client_secret": secret, "token": token}
        )
    except httpx.HTTPError as e:
        raise LinkedInAuthError("unreachable", "LinkedIn could not be reached") from e
    finally:
        if http is None:
            client.close()
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400:
        raise LinkedInAuthError(str(body.get("error", r.status_code)), str(body.get("error_description", ""))[:300])
    return body
