"""Settings sections belong to one company: saving for one never changes another's, only the company's super admin
changes them, and analytics use the settings of the account's company."""

from django.test import TestCase
from rest_framework.test import APIClient

from apps.workspace.services import settings_store
from core.models import Account, Company, CompanySetting, User
from tests.factories import sign_in

PERF = {"min_history": 12, "min_slot_posts": 4, "cut_high": 0.9, "cut_above": 0.65, "cut_average": 0.35, "cut_below": 0.1, "trend_threshold": 0.1}


class CompanySettingsTests(TestCase):
    def setUp(self):
        settings_store.invalidate()
        self.addCleanup(settings_store.invalidate)
        self.a = Company.objects.get_or_create(slug="avaibe", defaults={"name": "AVAIBE"})[0]
        self.b = Company.objects.create(name="Gulf Schools", slug="gulf-schools")
        self.acc_a = Account.objects.create(name="AVAIBE page", kind="company", company=self.a)
        self.acc_b = Account.objects.create(name="Gulf page", kind="company", company=self.b)
        self.owner_a = User.objects.create_user("owner@avaibe.com", company=self.a)
        self.owner_b = User.objects.create_user("owner@gulf.test", company=self.b)
        self.admin_b = User.objects.create_user("admin@gulf.test", company=self.b)
        Company.objects.filter(id=self.a.id).update(super_admin=self.owner_a)
        Company.objects.filter(id=self.b.id).update(super_admin=self.owner_b)

    def as_user(self, user):
        return sign_in(APIClient(), user)

    def test_super_admin_saves_only_their_own_company(self):
        c = self.as_user(self.owner_b)
        # A company_id for another company is ignored: settings are always your own company's
        res = c.put(f"/api/v1/settings/performance?company_id={self.a.id}", PERF, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(settings_store.get("performance", self.b.id)["min_history"], 12)
        self.assertEqual(settings_store.get("performance", self.a.id)["min_history"], settings_store.DEFAULTS["performance"]["min_history"])
        row = CompanySetting.objects.get(company=self.b, section="performance")
        self.assertEqual(row.created_by_id, self.owner_b.id)
        self.assertEqual(c.get("/api/v1/settings").json()["company_id"], self.b.id)
        c.post("/api/v1/settings/performance/reset")
        self.assertFalse(CompanySetting.objects.filter(company=self.b, section="performance").exists())

    def test_admins_read_settings_but_cannot_change_them(self):
        c = self.as_user(self.admin_b)
        self.assertEqual(c.get("/api/v1/settings").status_code, 200)
        self.assertEqual(c.put("/api/v1/settings/performance", PERF, format="json").status_code, 403)
        self.assertEqual(c.post("/api/v1/settings/performance/reset").status_code, 403)
        self.assertEqual(c.put("/api/v1/company", {"name": "Renamed"}, format="json").status_code, 403)

    def test_analytics_use_the_accounts_company_settings(self):
        from apps.accounts.auth.authentication import CurrentUser
        from apps.accounts.auth.permissions import check_account

        settings_store.save("performance", PERF, self.b.id)
        for person, acc, expected in [(self.admin_b, self.acc_b, 12), (self.owner_a, self.acc_a, 8)]:
            check_account(CurrentUser.from_user(User.objects.select_related("company").get(id=person.id)), acc.id)
            self.assertEqual(settings_store.get("performance")["min_history"], expected)
        settings_store.use_company(None)
        # and nobody reaches another company's account
        self.assertEqual(self.as_user(self.owner_a).get(f"/api/v1/analytics/overview?account_id={self.acc_b.id}").status_code, 404)

    def test_new_company_brand_kit_starts_empty(self):
        self.assertEqual(settings_store.get("brand", self.b.id)["company_summary"], "")
