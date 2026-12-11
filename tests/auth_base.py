"""Shared set-up for the sign-in and team tests: a company (AVAIBE) with a page, its owner and two admins."""

from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Account, Company, User
from tests.factories import sign_in

PASSWORD = "lime-harbour-42-sunset"
DETAILS = {"first_name": "Sara", "last_name": "Khan", "date_of_birth": "1994-03-21", "gender": "female", "phone": "+971 50 123 4567"}


class AuthTestCase(TestCase):
    def setUp(self):
        self.company = Company.objects.get_or_create(slug="avaibe", defaults={"name": "AVAIBE"})[0]
        self.acc = Account.objects.create(name="AVAIBE", kind="company", company=self.company)
        self.owner = User.objects.create_user("owner@avaibe.com", PASSWORD, company=self.company)
        self.admin = User.objects.create_user("admin@avaibe.com", PASSWORD, company=self.company)
        self.admin2 = User.objects.create_user("admin2@avaibe.com", company=self.company)
        Company.objects.filter(id=self.company.id).update(super_admin=self.owner)
        self.company.refresh_from_db()

    def as_user(self, user):
        return sign_in(APIClient(), user)

    def login(self, email, password, client=None):
        c = client or APIClient()
        return c, c.post("/api/v1/auth/login", {"email": email, "password": password}, format="json")
