"""What sign-up and invitations accept: email format, email domain, names. No real DNS lookups (mocked)."""

from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.accounts.serializers import RegisterSerializer
from apps.accounts.services import AuthError
from apps.accounts.services.addresses import require_deliverable

GOOD = {
    "first_name": "Sara",
    "last_name": "Khan",
    "date_of_birth": "1990-01-01",
    "gender": "female",
    "phone": "+971501234567",
    "email": "sara@example.com",
    "password": "Harbour2026",
}


def accepted(**changes) -> bool:
    return RegisterSerializer(data={**GOOD, **changes}).is_valid()


class EmailFormatTests(SimpleTestCase):
    def test_badly_formed_addresses_are_refused(self):
        for bad in [
            "a@b",
            "x@@y.com",
            "sara@gmail",
            "sara@gmail..com",
            "sara@.com",
            "sara@-x.com",
            "sara@x.c",
            ".sara@x.com",
            "sa,ra@x.com",
            "sara @x.com",
            "sara",
        ]:
            self.assertFalse(accepted(email=bad), bad)

    def test_real_addresses_are_accepted_and_lowercased(self):
        for good in ["sara@example.com", "sara.khan+news@gmail.com", "o'brien@school.ae", "  Sara@Example.COM "]:
            self.assertTrue(accepted(email=good), good)
        s = RegisterSerializer(data={**GOOD, "email": " Sara@Example.COM "})
        self.assertTrue(s.is_valid(), s.errors)
        self.assertEqual(s.validated_data["email"], "sara@example.com")


class NameTests(SimpleTestCase):
    def test_names_are_letters_with_spaces_hyphens_apostrophes_and_dots(self):
        for good in ["Sara", "Anne-Marie", "O'Brien", "D’Souza", "J. R.", "Mary Ann", "محمد", "Zoë"]:
            self.assertTrue(accepted(first_name=good), good)
        for bad in ["12345", "$$$", "<b>x</b>", "Sara2", "-Sara", "_", "Sara!"]:
            self.assertFalse(accepted(first_name=bad), bad)
            self.assertFalse(accepted(last_name=bad), bad)


@override_settings(EMAIL_DOMAIN_CHECK=True)
class EmailDomainTests(SimpleTestCase):
    def test_a_domain_that_cannot_receive_mail_is_refused(self):
        with mock.patch("apps.accounts.services.addresses.accepts_mail", return_value=False):
            with self.assertRaises(AuthError) as e:
                require_deliverable("sara@no-such-domain.example")
        self.assertEqual((e.exception.code, e.exception.status), ("undeliverable_email", 422))
        self.assertIn("no-such-domain.example", e.exception.message)

    def test_a_working_domain_or_an_unanswered_lookup_is_let_through(self):
        for answer in (True, None):  # None: DNS couldn't answer; the confirmation link is still the real check
            with mock.patch("apps.accounts.services.addresses.accepts_mail", return_value=answer):
                require_deliverable("sara@example.com")

    def test_null_mx_means_no_mail(self):
        from services.email import mail_domain

        null_mx = [mock.Mock(exchange=".")]
        with mock.patch("dns.resolver.Resolver.resolve", return_value=null_mx):
            self.assertFalse(mail_domain.accepts_mail("example.com"))
        with mock.patch("dns.resolver.Resolver.resolve", return_value=[mock.Mock(exchange="mx.example.com.")]):
            self.assertTrue(mail_domain.accepts_mail("example.com"))
