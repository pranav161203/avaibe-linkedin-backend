"""Self-service sign-up: "Create an account", the confirmation email, then the company."""

from datetime import timedelta
from unittest import mock

from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.auth.cookies import ACCESS_COOKIE
from common.timeutil import now_utc
from core.models import Company, User
from tests.auth_base import DETAILS, PASSWORD, AuthTestCase


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", EMAIL_HOST="smtp.test.invalid", DEFAULT_FROM_EMAIL="AVAIBE <no-reply@test.invalid>"
)
class SelfSignupTests(AuthTestCase):
    """Create an account: page 1 is personal details, confirmed by email; the company comes after (or never)."""

    NEW = {**DETAILS, "email": "Sara@NewSchool.test", "password": "harbour-copper-58-dune"}

    def setUp(self):
        super().setUp()
        for target in ("apps.accounts.services.signups._in_background", "apps.accounts.services.resets._in_background"):
            now = mock.patch(target, side_effect=lambda fn: fn())
            now.start()
            self.addCleanup(now.stop)

    def register(self, **kw):
        return APIClient().post("/api/v1/auth/register", {**self.NEW, **kw}, format="json")

    def token_from_email(self):
        from django.core import mail

        return mail.outbox[-1].body.split("token=")[1].split()[0]

    def signed_up(self):
        """A confirmed sign-up: the signed-in client and the new user (no company yet)."""
        self.register()
        c = APIClient()
        c.post("/api/v1/auth/register/confirm", {"token": self.token_from_email()}, format="json")
        return c, User.objects.get(email="sara@newschool.test")

    def test_sign_up_confirm_creates_the_person_without_a_company(self):
        from django.core import mail

        self.assertTrue(APIClient().get("/api/v1/auth/me").json()["methods"]["signup"])
        res = self.register()
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("dev_link", res.json())  # never outside local development
        self.assertFalse(User.objects.filter(email="sara@newschool.test").exists())  # not until confirmed
        self.assertEqual(mail.outbox[-1].to, ["sara@newschool.test"])
        raw = self.token_from_email()

        c = APIClient()
        done = c.post("/api/v1/auth/register/confirm", {"token": raw}, format="json")
        self.assertEqual(done.status_code, 201)
        self.assertIn(ACCESS_COOKIE, done.cookies)
        user = User.objects.get(email="sara@newschool.test")
        self.assertEqual((user.first_name, user.last_name, user.name, str(user.date_of_birth)), ("Sara", "Khan", "Sara Khan", "1994-03-21"))
        self.assertEqual((user.gender, user.phone, user.company_id, user.role, user.created_by_id), ("female", "+971501234567", None, None, user.id))
        self.assertNotIn(self.NEW["password"], user.password)  # stored as a hash
        self.assertTrue(user.check_password(self.NEW["password"]))
        me = c.get("/api/v1/auth/me").json()
        self.assertEqual((me["user"]["email"], me["user"]["role"], me["user"]["company"]), ("sara@newschool.test", None, None))
        self.assertIsNone(me["default_account_id"])
        # The sign-up request keeps no personal details once confirmed
        from core.models import SignupRequest

        row = SignupRequest.objects.get(email="sara@newschool.test")
        self.assertEqual((row.password_hash, row.first_name, row.phone, row.date_of_birth), ("", "", "", None))
        self.assertEqual(self.login("sara@newschool.test", self.NEW["password"])[1].status_code, 200)
        self.assertEqual(
            APIClient().post("/api/v1/auth/register/confirm", {"token": raw}, format="json").status_code, 409
        )  # already used: sign in instead

    def test_without_a_company_only_setup_is_reachable(self):
        c, _ = self.signed_up()
        self.assertEqual(c.get("/api/v1/accounts").json(), [])
        self.assertEqual(c.get("/api/v1/company").status_code, 404)
        for path in ("/api/v1/team", "/api/v1/settings", f"/api/v1/accounts/{self.acc.id}/page-daily", "/api/v1/posts"):
            self.assertEqual(c.get(path).status_code, 403, path)
        self.assertEqual(c.get("/api/v1/auth/sessions").status_code, 200)  # their own sign-in details still work

    def test_adding_the_company_later_makes_them_its_super_admin(self):
        c, user = self.signed_up()
        r = c.post("/api/v1/company", {"name": "New School", "linkedin_url": "new-school", "industry": "Education"}, format="json")
        self.assertEqual(r.status_code, 201)
        company = Company.objects.get(name="New School")
        self.assertEqual((company.super_admin_id, company.created_by_id), (user.id, user.id))
        me = c.get("/api/v1/auth/me").json()["user"]
        self.assertEqual((me["role"], me["company"]["name"]), ("superadmin", "New School"))
        self.assertEqual(c.get("/api/v1/team").json()["super_admin_id"], user.id)
        self.assertEqual(
            c.post("/api/v1/company", {"name": "Second Co", "linkedin_url": "second-co"}, format="json").status_code, 409
        )  # one per person

    def test_linkedin_page_given_with_the_company_becomes_its_first_page(self):
        c, _ = self.signed_up()
        bad = c.post("/api/v1/company", {"name": "New School", "linkedin_url": "https://www.linkedin.com/in/sara"}, format="json")
        self.assertEqual(bad.status_code, 422)  # a personal profile, not a company page
        self.assertEqual(c.post("/api/v1/company", {"name": "New School"}, format="json").status_code, 422)  # the page is required
        r = c.post("/api/v1/company", {"name": "New School", "linkedin_url": "linkedin.com/company/new-school", "country": "SA"}, format="json")
        self.assertEqual(r.status_code, 201)
        pages = c.get("/api/v1/accounts").json()
        self.assertEqual(
            [(p["name"], p["kind"], p["linkedin_url"]) for p in pages], [("New School", "company", "https://www.linkedin.com/company/new-school/")]
        )
        company = Company.objects.get(name="New School")
        self.assertEqual((company.default_account_id, company.country), (pages[0]["id"], "SA"))

    def test_invited_after_skipping_accepts_in_the_app(self):
        c, user = self.signed_up()
        inv = self.as_user(self.owner).post("/api/v1/team", {"email": "sara@newschool.test"}, format="json")
        self.assertEqual(inv.status_code, 201)
        waiting = c.get("/api/v1/auth/me").json()["invitations"]
        self.assertEqual([i["company"] for i in waiting], ["AVAIBE"])
        self.assertEqual(
            APIClient().post("/api/v1/auth/signup", {**DETAILS, "token": inv.json()["token"], "password": PASSWORD}, format="json").status_code, 409
        )
        self.assertEqual(c.post(f"/api/v1/auth/invitations/{waiting[0]['id']}/accept").status_code, 200)
        user.refresh_from_db()
        self.assertEqual((user.company_id, user.role), (self.company.id, "admin"))
        self.assertIn(self.acc.id, [a["id"] for a in c.get("/api/v1/accounts").json()])
        # someone already in a company can't be invited elsewhere
        self.assertEqual(self.as_user(self.owner).post("/api/v1/team", {"email": "admin@avaibe.com"}, format="json").status_code, 409)

    def test_personal_details_are_checked(self):
        self.assertEqual(self.register(phone="050 123 4567").status_code, 422)  # no country code
        self.assertEqual(self.register(date_of_birth="2015-01-01").status_code, 422)  # too young
        self.assertEqual(self.register(date_of_birth="2999-01-01").status_code, 422)
        self.assertEqual(self.register(gender="other").status_code, 422)
        self.assertEqual(self.register(first_name="  ").status_code, 422)
        self.assertEqual(self.register(gender="custom", gender_custom="Non-binary").status_code, 200)

    def test_existing_email_gets_same_reply_and_a_notice_not_an_account(self):
        from django.core import mail

        known, unknown = self.register(email="admin@avaibe.com"), self.register(email="nobody@elsewhere.test")
        self.assertEqual(known.status_code, unknown.status_code)
        self.assertEqual(set(known.json()), set(unknown.json()))
        notice = [m for m in mail.outbox if m.to == ["admin@avaibe.com"]][0]
        self.assertIn("already have", notice.subject)
        self.assertNotIn("token=", notice.body)
        self.assertEqual(User.objects.filter(email="admin@avaibe.com").count(), 1)

    def test_weak_password_and_bad_email_are_refused(self):
        self.assertEqual(self.register(password="12345").status_code, 400)
        self.assertEqual(self.register(password="abcdefgh").status_code, 400)  # no number
        self.assertEqual(self.register(password="12345678").status_code, 400)  # no letter
        self.assertEqual(self.register(password="Sara@NewSchool.test1").status_code, 400)  # like the email
        self.assertEqual(self.register(email="not-an-email").status_code, 422)
        from core.models import SignupRequest

        self.assertFalse(SignupRequest.objects.exists())
        self.assertEqual(self.register(password="sunset42").status_code, 200)  # 8 characters, a letter and a number

    def test_newer_link_replaces_older_expiry_and_hourly_limit(self):
        from django.core import mail

        from core.models import SignupRequest

        self.register()
        first = self.token_from_email()
        self.register()
        second = self.token_from_email()
        self.assertEqual(APIClient().post("/api/v1/auth/register/confirm", {"token": first}, format="json").status_code, 410)
        self.register()
        self.register()  # fourth in an hour: silently not sent
        self.assertEqual(len(mail.outbox), 3)
        SignupRequest.objects.update(expires_at=now_utc() - timedelta(minutes=1))
        self.assertEqual(APIClient().post("/api/v1/auth/register/confirm", {"token": second}, format="json").status_code, 410)
        self.assertFalse(User.objects.filter(email="sara@newschool.test").exists())

    def test_can_be_switched_off(self):
        with mock.patch.dict("os.environ", {"SIGNUP_ENABLED": "false"}):
            self.assertFalse(APIClient().get("/api/v1/auth/me").json()["methods"]["signup"])
            self.assertEqual(self.register().status_code, 403)

    def test_sign_ups_limited_per_network(self):
        limits = {
            "signin_failed": (20, timedelta(minutes=15)),
            "reset_requested": (10, timedelta(hours=1)),
            "signup_requested": (2, timedelta(hours=1)),
        }
        with mock.patch.dict("apps.accounts.services.ratelimit.LIMITS", limits):
            c = APIClient(REMOTE_ADDR="203.0.113.7")
            codes = [c.post("/api/v1/auth/register", {**self.NEW, "email": f"p{i}@x.test"}, format="json").status_code for i in range(3)]
            self.assertEqual(codes, [200, 200, 429])

    @override_settings(EMAIL_HOST="", DEBUG=True)
    def test_local_development_shows_the_links_instead_of_emailing(self):
        res = self.register()
        self.assertIn("/verify-email?token=", res.json()["dev_link"])
        reset = APIClient().post("/api/v1/auth/password-reset/request", {"email": "admin@avaibe.com"}, format="json")
        self.assertIn("/reset-password?token=", reset.json()["dev_link"])
        self.assertTrue(APIClient().get("/api/v1/auth/me").json()["methods"]["password_reset"])

    @override_settings(EMAIL_HOST="")
    def test_needs_a_mail_server_outside_local_development(self):
        self.assertEqual(self.register().status_code, 400)

    def test_second_company_signs_up_sets_up_and_sees_only_its_own(self):
        """A new customer from sign-up to a set-up company, checked step by step, never seeing AVAIBE's data."""
        from datetime import datetime, timezone

        from core.models import Post

        self.as_user(self.owner).put("/api/v1/settings/brand", {"company_summary": "AVAIBE secret plan", "services": ["ERP"]}, format="json")
        c, user = self.signed_up()
        self.assertEqual(c.post("/api/v1/company", {"name": "New School", "linkedin_url": "new-school"}, format="json").status_code, 201)
        company = Company.objects.get(name="New School")

        def todo():
            got = c.get("/api/v1/company/setup").json()
            self.assertEqual(got["total"], 5)
            return [s["key"] for s in got["steps"] if not s["done"]]

        self.assertEqual(todo(), ["brand", "audience", "linkedin", "knowledge", "team"])
        brand = c.get("/api/v1/settings").json()["current"]["brand"]
        self.assertEqual(brand["company_summary"], "")  # AVAIBE's brand kit isn't shown to another company
        r = c.put("/api/v1/settings/brand", {**brand, "company_summary": "A school in Riyadh", "services": ["Admissions"]}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(todo(), ["audience", "linkedin", "knowledge", "team"])
        c.put("/api/v1/settings/brand", {**r.json(), "target_segments": ["Parents"]}, format="json")
        page = c.get("/api/v1/accounts").json()
        self.assertEqual([p["name"] for p in page], ["New School"])  # only its own page
        Post.objects.create(account_id=page[0]["id"], published_at=datetime(2026, 12, 1, tzinfo=timezone.utc), format="text", caption="Hi")
        self.assertEqual(c.post("/api/v1/knowledge", {"title": "About us", "content": "We teach."}, format="json").status_code, 201)
        self.assertEqual(todo(), ["team"])
        self.assertEqual(c.post("/api/v1/team", {"email": "teacher@newschool.test"}, format="json").status_code, 201)
        self.assertEqual(todo(), [])

        # Each company still sees only its own
        avaibe = self.as_user(self.owner)
        self.assertNotIn(page[0]["id"], [p["id"] for p in avaibe.get("/api/v1/accounts").json()])
        self.assertEqual(avaibe.get(f"/api/v1/posts?account_id={page[0]['id']}").status_code, 404)
        self.assertEqual(avaibe.get(f"/api/v1/knowledge?account_id={self.acc.id}").json()["sources"], [])
        self.assertEqual(avaibe.get("/api/v1/settings").json()["current"]["brand"]["company_summary"], "AVAIBE secret plan")
        self.assertIn("linkedin", [s["key"] for s in avaibe.get("/api/v1/company/setup").json()["steps"] if not s["done"]])
        self.assertEqual(c.get(f"/api/v1/posts?account_id={self.acc.id}").status_code, 404)
        self.assertEqual(company.super_admin_id, user.id)
