"""What a signed-in person without a company may reach, and the limits on bursts of requests (throttling)."""

from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.auth.throttling import WriteThrottle
from core.models import User
from tests.factories import as_owner, make_account, sign_in

RATES = {"auth": "3/min", "ai": "2/min", "import": "2/min"}


class WithoutCompanyTests(TestCase):
    """Someone who skipped adding their company at sign-up reaches only the views marked @without_company."""

    def setUp(self):
        self.client = sign_in(APIClient(), User.objects.create_user("solo@example.test", "pw-for-tests-1"))

    def test_only_the_marked_views(self):
        c = self.client
        self.assertEqual(c.get("/api/v1/auth/sessions").status_code, 200)
        self.assertEqual(c.get("/api/v1/accounts").json(), [])  # the page list the app loads everywhere: empty
        r = c.post("/api/v1/accounts", {"name": "Page", "linkedin_url": "https://www.linkedin.com/company/x"}, format="json")
        self.assertEqual((r.status_code, r.json()["detail"]), (403, "Add your company first"))  # reads only
        for path in ("/api/v1/posts", "/api/v1/team", "/api/v1/leads", "/api/v1/settings"):
            self.assertEqual(c.get(path).status_code, 403, path)
        self.assertEqual(c.get("/api/v1/company").status_code, 404)  # reachable: "you have not added a company yet"
        r = c.post("/api/v1/company", {"name": "Solo Ltd", "linkedin_url": "solo-ltd"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(c.get("/api/v1/posts").status_code, 200)  # with a company, everything else opens


@mock.patch.object(WriteThrottle, "THROTTLE_RATES", RATES)
class ThrottleTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_sign_in_attempts_per_network(self):
        c = APIClient()
        for _ in range(3):
            self.assertNotEqual(c.post("/api/v1/auth/login", {"email": "x@y.test", "password": "nope"}, format="json").status_code, 429)
        r = c.post("/api/v1/auth/login", {"email": "x@y.test", "password": "nope"}, format="json")
        self.assertEqual(r.status_code, 429)
        self.assertRegex(r.json()["detail"], r"^Too many requests\. Try again in \d+ seconds\.$")
        # Another network still gets in; reading is never limited
        other = APIClient(REMOTE_ADDR="203.0.113.9")
        self.assertNotEqual(other.post("/api/v1/auth/login", {"email": "x@y.test", "password": "nope"}, format="json").status_code, 429)
        for _ in range(5):
            self.assertNotEqual(c.get("/api/v1/auth/password-reset/check", {"token": "t"}).status_code, 429)

    def test_ai_requests_per_person(self):
        client = APIClient()
        with as_owner():
            acc = make_account(name="Page", kind="company")
            for _ in range(5):
                self.assertNotEqual(client.get("/api/v1/ai/ideas", {"account_id": acc.id}).status_code, 429)
            codes = [client.post("/api/v1/ai/post-assist", {"account_id": acc.id}, format="json").status_code for _ in range(3)]
        self.assertNotEqual(codes[0], 429)
        self.assertEqual(codes[-1], 429)
