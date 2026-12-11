"""Sending email through Brevo's API over HTTPS, as a Django email backend.

Used when BREVO_API_KEY is set (config/settings/base.py). The hosting's free plan (Render) blocks the SMTP ports, so
the app sends over HTTPS instead; nothing else changes: services still call Django's send_mail / EmailMessage.
The sender is DEFAULT_FROM_EMAIL, which must be a sender (or domain) verified in Brevo.
"""

from email.utils import parseaddr

import httpx
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

API_URL = "https://api.brevo.com/v3/smtp/email"


class BrevoError(Exception):
    """Brevo refused the message (bad key, sender not verified, limit reached...). The status goes to the log."""


class EmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages) -> int:
        sent = 0
        for message in email_messages:
            try:
                self._send(message)
            except Exception:
                if not self.fail_silently:
                    raise
            else:
                sent += 1
        return sent

    @staticmethod
    def _send(message) -> None:
        name, address = parseaddr(message.from_email or settings.DEFAULT_FROM_EMAIL)
        body = {
            "sender": {"email": address, **({"name": name} if name else {})},
            "to": [{"email": to} for to in message.to],
            "subject": message.subject,
            "textContent": message.body,
        }
        html = next((content for content, mime in getattr(message, "alternatives", []) if mime == "text/html"), None)
        if html:
            body["htmlContent"] = html
        r = httpx.post(
            API_URL,
            json=body,
            headers={"api-key": settings.BREVO_API_KEY, "accept": "application/json"},
            timeout=settings.EMAIL_TIMEOUT,
        )
        if r.status_code >= 300:
            raise BrevoError(f"Brevo answered {r.status_code}")
