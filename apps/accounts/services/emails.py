"""Invitation, sign-up confirmation and password reset emails. Sent when email is configured (common.conf.email_configured:
Brevo's API or SMTP); otherwise the person who invited copies the link from the app. A failed send never cancels the invitation: the link still works."""

import logging
from html import escape

from django.core.mail import EmailMultiAlternatives

from common.conf import email_configured
from common.timeutil import local_zone, now_utc, to_local
from core.models import Invitation

log = logging.getLogger("emails")

PRODUCT = "AVAIBE LinkedIn Intelligence"


def _html(heading: str, intro: str, button: str, link: str, note: str) -> str:
    """The shared email layout: product name, heading, one button, a note and the plain link."""
    return f"""<!doctype html>
<html><body style="margin:0;padding:24px;background:#f3f2f0;font-family:Segoe UI,Helvetica,Arial,sans-serif;color:#1c1b1a">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
    <table role="presentation" width="520" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border-radius:16px;padding:32px">
      <tr><td style="font-size:13px;letter-spacing:.04em;text-transform:uppercase;color:#6b6865">{escape(PRODUCT)}</td></tr>
      <tr><td style="padding-top:16px;font-size:20px;font-weight:600">{escape(heading)}</td></tr>
      <tr><td style="padding-top:12px;font-size:15px;line-height:1.5">{escape(intro)}</td></tr>
      <tr><td style="padding-top:24px">
        <a href="{escape(link)}" style="display:inline-block;background:#c4482a;color:#ffffff;text-decoration:none;font-weight:600;font-size:15px;padding:12px 22px;border-radius:999px">{escape(button)}</a>
      </td></tr>
      <tr><td style="padding-top:24px;font-size:13px;line-height:1.5;color:#6b6865">{escape(note)}</td></tr>
      <tr><td style="padding-top:12px;font-size:12px;line-height:1.5;color:#8a8682;word-break:break-all">If the button does not work, open this link: {escape(link)}</td></tr>
    </table>
  </td></tr></table>
</body></html>"""


def _when(dt) -> str:
    """In the company's time zone when the email is sent from a signed-in request, otherwise UTC; the zone is named."""
    return f"{to_local(dt):%d %B %Y, %H:%M} ({local_zone().key})"


def _content(inv: Invitation, link: str, inviter: str) -> tuple[str, str, str]:
    """(subject, plain text, html) for one invitation."""
    where = inv.company.name
    subject = f"Invitation to join {where}"
    intro = f"{inviter} has invited you to join {where} on {PRODUCT} as an admin."
    note = f"This link can be used once and expires on {_when(inv.expires_at)}. If you were not expecting this invitation, you can ignore this email."
    text = f"{intro}\n\nAccept the invitation and set up your account:\n{link}\n\n{note}\n"
    return subject, text, _html(subject, intro, "Accept invitation", link, note)


def _send(to: str, subject: str, text: str, html: str, what: str) -> bool:
    msg = EmailMultiAlternatives(subject, text, to=[to])
    msg.attach_alternative(html, "text/html")
    try:
        msg.send()
    except Exception as e:  # network, authentication or refused by the email service: the cause goes to the log only
        log.warning("%s: email not sent (%s)", what, type(e).__name__)
        return False
    return True


def send_invitation(inv: Invitation, link: str, inviter: str) -> bool:
    """Email the sign-up link. True when sent (and recorded on the invitation); False when email is off or the
    mail server refused. The reason is logged, never shown with server details."""
    if not email_configured():
        return False
    subject, text, html = _content(inv, link, inviter)
    if not _send(inv.email, subject, text, html, f"Invitation {inv.id}"):
        return False  # the link still works and is shown to copy
    inv.emailed_at = now_utc()
    inv.save(update_fields=["emailed_at"])
    return True


def send_password_reset(email: str, link: str, expires_at) -> bool:
    """Email a password reset link. False when email is off or the mail server refused."""
    if not email_configured():
        return False
    subject = "Reset your password"
    intro = f"A password reset was requested for your {PRODUCT} account ({email})."
    note = (
        f"This link can be used once and expires on {_when(expires_at)}. If you did not request a password reset, "
        "you can ignore this email; your password will not change."
    )
    text = f"{intro}\n\nChoose a new password:\n{link}\n\n{note}\n"
    return _send(email, subject, text, _html(subject, intro, "Reset password", link, note), "Password reset")


def send_signup_confirmation(email: str, first_name: str, link: str, expires_at) -> bool:
    """Email the link that confirms a self-service sign-up. False when email is off or the mail server refused."""
    if not email_configured():
        return False
    subject = f"Confirm your email for {PRODUCT}"
    intro = f"Hello {first_name}, thank you for creating your {PRODUCT} account. Confirm your email address to finish setting it up."
    note = f"This link can be used once and expires on {_when(expires_at)}. If you did not create this account, you can ignore this email."
    text = f"{intro}\n\nConfirm your email:\n{link}\n\n{note}\n"
    return _send(email, subject, text, _html(subject, intro, "Confirm email", link, note), "Sign-up confirmation")


def send_account_exists(email: str, signin_link: str, reset_link: str) -> bool:
    """Someone tried to create an account with an email that already has one: tell its owner, without making a
    second account. The sign-up screen shows the same reply either way."""
    if not email_configured():
        return False
    subject = f"You already have an account for {PRODUCT}"
    intro = (
        f"Someone tried to create a new {PRODUCT} account with this email address ({email}), which already has one. "
        "Sign in with your existing account instead."
    )
    note = f"If you have forgotten your password, reset it here: {reset_link}. If this was not you, you can ignore this email."
    text = f"{intro}\n\nSign in:\n{signin_link}\n\n{note}\n"
    return _send(email, subject, text, _html(subject, intro, "Sign in", signin_link, note), "Account exists")
