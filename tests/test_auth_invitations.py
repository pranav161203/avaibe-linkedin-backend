"""Invitations: inviting admins, the emailed link, signing up from it."""

from datetime import timedelta
from unittest import mock

from django.test import override_settings
from rest_framework.test import APIClient

from common.timeutil import now_utc
from core.models import Invitation, User
from tests.auth_base import DETAILS, PASSWORD, AuthTestCase


class InvitationTests(AuthTestCase):
    def test_invite_then_sign_up(self):
        link = self.as_user(self.owner).post("/api/v1/team", {"email": "Sara@avaibe.com"}, format="json").json()
        token = link["token"]
        self.assertFalse(Invitation.objects.filter(token_hash=token).exists())  # only the hash is stored

        c = APIClient()
        info = c.get(f"/api/v1/auth/invitation?token={token}").json()
        self.assertEqual(info, {"email": "sara@avaibe.com", "company": "AVAIBE"})
        weak = c.post("/api/v1/auth/signup", {**DETAILS, "token": token, "password": "12345678"}, format="json")
        self.assertEqual(weak.status_code, 400)
        r = c.post("/api/v1/auth/signup", {**DETAILS, "token": token, "password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 201)
        u = User.objects.get(email="sara@avaibe.com")
        self.assertEqual((u.role, u.company_id, u.created_by_id), ("admin", self.company.id, self.owner.id))
        self.assertEqual((u.name, u.phone, str(u.date_of_birth), u.gender), ("Sara Khan", "+971501234567", "1994-03-21", "female"))
        self.assertEqual(c.get("/api/v1/auth/me").json()["user"]["email"], "sara@avaibe.com")  # signed in straight away
        again = APIClient().post("/api/v1/auth/signup", {**DETAILS, "token": token, "password": PASSWORD}, format="json")
        self.assertEqual(again.status_code, 410)  # one use only

    def test_a_new_link_replaces_the_old_one_and_expired_links_fail(self):
        a = self.as_user(self.owner)
        first = a.post("/api/v1/team", {"email": "sam@avaibe.com"}, format="json").json()
        second = a.post(f"/api/v1/team/invitations/{first['id']}/renew").json()
        c = APIClient()
        self.assertEqual(c.get(f"/api/v1/auth/invitation?token={first['token']}").status_code, 404)
        self.assertEqual(c.get(f"/api/v1/auth/invitation?token={second['token']}").status_code, 200)
        Invitation.objects.update(expires_at=now_utc() - timedelta(minutes=1))
        self.assertEqual(c.get(f"/api/v1/auth/invitation?token={second['token']}").status_code, 410)


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", EMAIL_HOST="smtp.test.invalid", DEFAULT_FROM_EMAIL="AVAIBE <no-reply@test.invalid>"
)
class InvitationEmailTests(AuthTestCase):
    """With a mail server set, inviting someone emails them the link; without one, or if sending fails, the
    invitation still works and the link is shown to copy."""

    def invite(self, email="new.editor@school.test"):
        return self.as_user(self.owner).post("/api/v1/team", {"email": email}, format="json")

    def test_invitation_is_emailed(self):
        from django.core import mail

        res = self.invite()
        self.assertEqual(res.status_code, 201)
        body = res.json()
        self.assertTrue(body["email_sent"])
        self.assertIsNotNone(body["emailed_at"])
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ["new.editor@school.test"])
        self.assertEqual(msg.subject, "Invitation to join AVAIBE")
        self.assertIn(body["link"], msg.body)
        self.assertIn(body["link"], msg.alternatives[0][0])
        self.assertTrue(self.as_user(self.admin).get("/api/v1/team").json()["email_enabled"])

    def test_renewing_sends_the_new_link(self):
        from django.core import mail

        inv_id = self.invite().json()["id"]
        renewed = self.as_user(self.owner).post(f"/api/v1/team/invitations/{inv_id}/renew").json()
        self.assertTrue(renewed["email_sent"])
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn(renewed["link"], mail.outbox[1].body)

    def test_failed_send_keeps_the_invitation(self):
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("connection refused")):
            res = self.invite()
        self.assertEqual(res.status_code, 201)
        self.assertFalse(res.json()["email_sent"])
        self.assertIsNone(res.json()["emailed_at"])
        self.assertTrue(Invitation.objects.filter(email="new.editor@school.test", revoked_at__isnull=True).exists())

    @override_settings(EMAIL_HOST="")
    def test_no_mail_server_means_link_only(self):
        from django.core import mail

        res = self.invite()
        self.assertFalse(res.json()["email_sent"])
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(self.as_user(self.admin).get("/api/v1/team").json()["email_enabled"])
