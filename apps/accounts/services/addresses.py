"""Checks on an email address before the app sends anything to it (sign-up, invitations). The format is already
checked by the schemas (common/fields.py: clean_email); this checks that the domain can receive mail."""

from django.conf import settings

from apps.accounts.services import AuthError
from services.email.mail_domain import accepts_mail


def require_deliverable(email: str) -> None:
    """AuthError when the email's domain can't receive mail. When DNS can't answer, the address is given the benefit
    of the doubt: the confirmation link is the real check, and a slow DNS server must not block a real person."""
    if not settings.EMAIL_DOMAIN_CHECK:
        return
    domain = email.rsplit("@", 1)[-1]
    if accepts_mail(domain) is False:
        raise AuthError("undeliverable_email", f"{domain} can't receive email. Check the address for typos.", status=422)
