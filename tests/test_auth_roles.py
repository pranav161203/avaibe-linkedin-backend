"""The two roles (one super admin per company, admins), transfer of ownership, company setup and keeping companies apart."""

import io
from unittest import mock

from django.core.management import call_command
from rest_framework.test import APIClient

from core.models import Account, Company, User
from tests.auth_base import PASSWORD, AuthTestCase
from tests.factories import sign_in


class RolesAndSecurityTests(AuthTestCase):
    """Two roles, enforced on the server (not just in the screens)."""

    def test_team_shape_one_super_admin_and_a_list_of_admins(self):
        team = self.as_user(self.admin).get("/api/v1/team").json()
        self.assertEqual(team["company_id"], self.company.id)
        self.assertEqual(team["super_admin_id"], self.owner.id)
        self.assertEqual(sorted(team["admin_ids"]), sorted([self.admin.id, self.admin2.id]))
        self.assertEqual({m["email"]: m["role"] for m in team["members"]}["owner@avaibe.com"], "superadmin")
        me = self.as_user(self.admin).get("/api/v1/auth/me").json()["user"]
        self.assertEqual(me["role"], "admin")

    def test_only_the_super_admin_invites_and_removes_admins(self):
        a = self.as_user(self.admin)
        self.assertEqual(a.post("/api/v1/team", {"email": "new@avaibe.com"}, format="json").status_code, 403)
        self.assertEqual(a.delete(f"/api/v1/team/{self.admin2.id}").status_code, 403)
        self.assertEqual(a.post(f"/api/v1/team/{self.admin.id}/transfer-ownership").status_code, 403)

        o = self.as_user(self.owner)
        r = o.post("/api/v1/team", {"email": "new@avaibe.com"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertIn("/signup?token=", r.json()["link"])
        self.assertFalse(User.objects.filter(email="new@avaibe.com").exists())  # an invitation, not an account yet
        self.assertEqual(o.delete(f"/api/v1/team/{self.owner.id}").status_code, 400)  # not yourself
        v = self.as_user(self.admin2)
        self.assertEqual(o.delete(f"/api/v1/team/{self.admin2.id}").status_code, 204)
        self.assertEqual(v.get("/api/v1/accounts").status_code, 401)  # removed: access ends at once
        kept = User.objects.get(id=self.admin2.id)
        self.assertEqual((kept.company_id, kept.role), (None, None))  # the account stays, without the company

    def test_transfer_ownership_swaps_the_roles_and_keeps_created_fields(self):
        before = {u.id: (u.created_by_id, u.created_at) for u in User.objects.all()}
        company_created = (self.company.created_by_id, self.company.created_at)

        r = self.as_user(self.owner).post(f"/api/v1/team/{self.admin.id}/transfer-ownership")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["super_admin_id"], self.admin.id)
        self.assertEqual(self.as_user(self.admin).get("/api/v1/auth/me").json()["user"]["role"], "superadmin")
        self.assertEqual(self.as_user(self.owner).get("/api/v1/auth/me").json()["user"]["role"], "admin")

        company = Company.objects.get(id=self.company.id)
        self.assertEqual((company.created_by_id, company.created_at), company_created)
        self.assertEqual(company.updated_by_id, self.owner.id)
        for u in User.objects.all():
            self.assertEqual((u.created_by_id, u.created_at), before[u.id])  # never changes
        self.assertEqual(User.objects.get(id=self.admin.id).updated_by_id, self.owner.id)
        self.assertEqual(User.objects.get(id=self.owner.id).updated_by_id, self.owner.id)

        # The previous super admin is now an admin: they can't hand it back themselves
        self.assertEqual(self.as_user(self.owner).post(f"/api/v1/team/{self.owner.id}/transfer-ownership").status_code, 403)
        self.assertEqual(self.as_user(self.admin).post(f"/api/v1/team/{self.owner.id}/transfer-ownership").status_code, 200)

    def test_transfer_only_within_the_company(self):
        other = Company.objects.create(name="Elsewhere", slug="elsewhere")
        stranger = User.objects.create_user("s@elsewhere.test", company=other)
        o = self.as_user(self.owner)
        self.assertEqual(o.post(f"/api/v1/team/{stranger.id}/transfer-ownership").status_code, 404)
        self.assertEqual(o.post(f"/api/v1/team/{self.owner.id}/transfer-ownership").status_code, 400)
        self.assertEqual(o.delete(f"/api/v1/team/{stranger.id}").status_code, 404)

    def test_super_admin_only_actions_are_refused_for_admins(self):
        a = self.as_user(self.admin)
        self.assertEqual(
            a.post("/api/v1/accounts", {"name": "Second page", "kind": "company", "linkedin_url": "second-page"}, format="json").status_code, 403
        )
        self.assertEqual(a.put("/api/v1/settings/brand", {}, format="json").status_code, 403)
        self.assertEqual(a.put("/api/v1/company", {"name": "Renamed"}, format="json").status_code, 403)
        self.assertEqual(a.put("/api/v1/company", {"default_account_id": self.acc.id}, format="json").status_code, 403)
        # Everyday work is open to admins
        self.assertEqual(a.get("/api/v1/accounts").status_code, 200)
        r = a.post("/api/v1/planner", {"account_id": self.acc.id, "caption": "x", "goal": "brand"}, format="json")
        self.assertEqual(r.status_code, 201)
        # The super admin can do the setup
        o = self.as_user(self.owner)
        self.assertEqual(o.put("/api/v1/company", {"name": "AVAIBE Technologies"}, format="json").status_code, 200)
        self.assertEqual(o.post("/api/v1/accounts", {"name": "Second page", "kind": "company"}, format="json").status_code, 422)  # needs its link
        bad = o.post("/api/v1/accounts", {"name": "Second page", "linkedin_url": "https://www.linkedin.com/in/sara"}, format="json")
        self.assertEqual(bad.status_code, 422)  # a personal profile, not a company page
        page = o.post(
            "/api/v1/accounts", {"name": "Second page", "kind": "company", "linkedin_url": "linkedin.com/company/second-page"}, format="json"
        ).json()
        self.assertEqual(Account.objects.get(id=page["id"]).company_id, self.company.id)
        self.assertEqual(page["linkedin_url"], "https://www.linkedin.com/company/second-page/")
        again = o.post("/api/v1/accounts", {"name": "Same page", "linkedin_url": "second-page"}, format="json")
        self.assertEqual(again.status_code, 409)  # each page once per company
        self.assertEqual(
            o.post("/api/v1/accounts", {"name": "Founder", "kind": "founder", "linkedin_url": "founder"}, format="json").status_code, 422
        )  # company pages only

    def test_nobody_gets_in_without_signing_in(self):
        self.assertEqual(APIClient().get("/api/v1/accounts").status_code, 401)
        self.assertEqual(
            APIClient().post("/api/v1/planner", {"account_id": self.acc.id, "caption": "x", "goal": "brand"}, format="json").status_code, 401
        )
        self.assertIsNone(APIClient().get("/api/v1/auth/me").json()["user"])

    def test_companies_never_see_each_other(self):
        other = Company.objects.create(name="Gulf Schools", slug="gulf-schools")
        head = User.objects.create_user("head@gsg.example", company=other)
        Company.objects.filter(id=other.id).update(super_admin=head)
        c = self.as_user(head)
        self.assertEqual(c.get("/api/v1/accounts").json(), [])  # none of AVAIBE's accounts
        self.assertEqual(c.get(f"/api/v1/accounts/{self.acc.id}/page-daily").status_code, 404)
        self.assertEqual(c.get("/api/v1/settings").json()["company_id"], other.id)
        self.assertEqual({m["email"] for m in c.get("/api/v1/team").json()["members"]}, {"head@gsg.example"})
        self.assertEqual(c.get("/api/v1/company").json()["name"], "Gulf Schools")
        # pausing the company (staff, in /admin) signs its people out at once
        Company.objects.filter(id=other.id).update(is_active=False)
        self.assertEqual(c.get("/api/v1/accounts").status_code, 401)

    def test_create_owner_for_a_company_without_one(self):
        from django.core.management.base import CommandError

        legacy = Company.objects.create(name="Legacy Co", slug="legacy")
        call_command("create_owner", company="legacy", email="Boss@Legacy.test", name="Boss", password=PASSWORD, stdout=io.StringIO())
        boss = User.objects.get(email="boss@legacy.test")
        self.assertEqual((boss.company_id, boss.role), (legacy.id, "superadmin"))
        self.assertEqual(self.login("boss@legacy.test", PASSWORD)[1].status_code, 200)
        with self.assertRaises(CommandError):  # already has an owner: use Transfer ownership
            call_command("create_owner", company="legacy", email="two@legacy.test", password=PASSWORD, stdout=io.StringIO())
        Company.objects.create(name="Weak Co", slug="weak")
        with self.assertRaises(CommandError):  # weak password: no account is made
            call_command("create_owner", company="weak", email="x@weak.test", password="12345", stdout=io.StringIO())
        self.assertFalse(User.objects.filter(email="x@weak.test").exists())

    def test_database_screens_are_staff_only(self):
        c = APIClient()
        c.force_login(self.owner)  # the /admin screens keep Django's own session
        self.assertNotEqual(c.get("/admin/core/user/").status_code, 200)
        call_command("grant_staff", "owner@avaibe.com", stdout=io.StringIO())
        self.assertTrue(User.objects.get(id=self.owner.id).is_staff)
        c.force_login(User.objects.get(id=self.owner.id))
        self.assertEqual(c.get("/admin/core/user/").status_code, 200)


class SetupDetailTests(AuthTestCase):
    """Setting names and usage are for the super admin; admins get a plain message."""

    def test_ai_not_configured_message_depends_on_role(self):
        body = {"account_id": self.acc.id, "format": "text", "caption": "Hi"}
        with mock.patch("apps.ai.llm.provider", return_value="anthropic"), mock.patch("apps.ai.llm.configured", return_value=False):
            admin = self.as_user(self.admin).post("/api/v1/ai/post-assist", body, format="json").json()["detail"]
            owner = self.as_user(self.owner).post("/api/v1/ai/post-assist", body, format="json").json()["detail"]
        self.assertNotIn("ANTHROPIC_API_KEY", admin)
        self.assertIn("not set up on this server", admin)
        self.assertIn("ANTHROPIC_API_KEY", owner)

    def test_ai_status_hides_key_hint_and_usage_from_admins(self):
        with mock.patch("apps.ai.llm.provider", return_value="anthropic"), mock.patch("apps.ai.claude.ANTHROPIC_API_KEY", "sk-test-abcdefgh"):
            admin = self.as_user(self.admin).get("/api/v1/settings/ai").json()
            owner = self.as_user(self.owner).get("/api/v1/settings/ai").json()
        self.assertIsNone(admin["key_hint"])
        self.assertIsNone(admin["usage"])
        self.assertIn("daily_limit_per_account", admin)
        self.assertEqual((owner["key_hint"], owner["provider"], owner["web_search"]), ("…efgh", "anthropic", True))
        self.assertIsNotNone(owner["usage"])

    def test_company_names_can_repeat(self):
        u = User.objects.create_user("x@other.test", PASSWORD)
        c = sign_in(APIClient(), u)
        self.assertEqual(c.post("/api/v1/company", {"name": "AVAIBE", "linkedin_url": "avaibe-two"}, format="json").status_code, 201)
        self.assertEqual(Company.objects.filter(name__iexact="avaibe").count(), 2)

    def test_no_company_means_no_page_to_open(self):
        u = User.objects.create_user("y@other.test", PASSWORD)
        c = sign_in(APIClient(), u)
        self.assertIsNone(c.get("/api/v1/auth/me").json()["default_account_id"])
        self.assertEqual(c.get("/api/v1/accounts").json(), [])
