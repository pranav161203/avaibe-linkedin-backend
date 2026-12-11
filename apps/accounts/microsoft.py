"""Microsoft Entra ID (MSAL) client for sign-in. Configured from MS_* in .env (see docs/microsoft-signin-setup.md)."""

from common.conf import microsoft_settings

SCOPES = ["User.Read"]  # openid/profile/offline_access are added by MSAL automatically


def msal_app():
    """Separated so tests can replace it with a fake."""
    import msal

    tenant_id, client_id, client_secret = microsoft_settings()
    return msal.ConfidentialClientApplication(
        client_id,
        authority=f"https://login.microsoftonline.com/{tenant_id}",
        client_credential=client_secret,
    )
