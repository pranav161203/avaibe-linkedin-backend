"""Email over Brevo's API (HTTPS), used where the hosting blocks SMTP. Never calls Brevo: httpx is replaced."""

from unittest import mock

from django.core.mail import EmailMultiAlternatives
from django.test import SimpleTestCase, override_settings

from apps.accounts.services import emails
from common.conf import email_configured

BREVO = {
    "EMAIL_BACKEND": "services.email.brevo.EmailBackend",
    "BREVO_API_KEY": "test-key",
    "EMAIL_HOST": "",
    "DEFAULT_FROM_EMAIL": "AVAIBE <no-reply@avaibe.test>",
}


@override_settings(**BREVO)
class BrevoEmailTests(SimpleTestCase):
    def test_the_message_goes_to_brevo_with_text_and_html(self):
        with mock.patch("services.email.brevo.httpx.post", return_value=mock.Mock(status_code=201)) as post:
            msg = EmailMultiAlternatives("Confirm your email", "Plain text", to=["sara@example.test"])
            msg.attach_alternative("<p>Html</p>", "text/html")
            self.assertEqual(msg.send(), 1)
        url, kw = post.call_args.args[0], post.call_args.kwargs
        self.assertEqual(url, "https://api.brevo.com/v3/smtp/email")
        self.assertEqual(kw["headers"]["api-key"], "test-key")
        self.assertEqual(kw["json"]["sender"], {"email": "no-reply@avaibe.test", "name": "AVAIBE"})
        self.assertEqual(kw["json"]["to"], [{"email": "sara@example.test"}])
        self.assertEqual(
            (kw["json"]["subject"], kw["json"]["textContent"], kw["json"]["htmlContent"]), ("Confirm your email", "Plain text", "<p>Html</p>")
        )

    def test_a_refused_send_is_logged_not_raised(self):
        with mock.patch("services.email.brevo.httpx.post", return_value=mock.Mock(status_code=401)), self.assertLogs("emails", "WARNING") as logs:
            self.assertFalse(emails._send("sara@example.test", "Subject", "text", "<p>html</p>", "Test"))
        self.assertIn("BrevoError", logs.output[0])

    def test_email_counts_as_configured_with_brevo_alone(self):
        self.assertTrue(email_configured())
        with override_settings(BREVO_API_KEY=""):
            self.assertFalse(email_configured())
