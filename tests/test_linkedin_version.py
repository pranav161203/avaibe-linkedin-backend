"""LinkedIn connection settings: the app moves to a newer API version before LinkedIn retires it, a retired version is
explained to the team instead of a bare error code, and the redirect address LinkedIn checks is built correctly."""

from datetime import date
from unittest import mock

from django.test import SimpleTestCase, TestCase

from apps.linkedin_client.community_api import LinkedInAPIError
from apps.linkedin_connect.services import connection as li
from apps.publishing.services import _refused
from common import conf
from common.constants.linkedin import VERSION_UPDATE_MONTHS

RETIRED = LinkedInAPIError(426, {"code": "NONEXISTENT_VERSION", "message": "Requested version 202511 is not active"})


def months_old(version: str, today: date) -> int:
    return (today.year - int(version[:4])) * 12 + today.month - int(version[4:6])


class VersionAgeTests(SimpleTestCase):
    def test_api_version_is_recent(self):
        """Fails about two months before LinkedIn may retire the version: follow docs/linkedin-api-versions.md."""
        age = months_old(conf.LINKEDIN_API_VERSION, date.today())
        self.assertLessEqual(
            age,
            VERSION_UPDATE_MONTHS,
            f"LinkedIn API version {conf.LINKEDIN_API_VERSION} is {age} months old; move to a newer one (docs/linkedin-api-versions.md).",
        )

    def test_months_old(self):
        self.assertEqual(months_old("202611", date(2027, 9, 30)), 10)
        self.assertEqual(months_old("202611", date(2026, 12, 8)), 1)


class RetiredVersionTests(TestCase):
    def test_retired_version_is_explained(self):
        with self.assertLogs("apps.linkedin_connect.services.connection", "ERROR") as logs:
            self.assertEqual(li._failure(RETIRED), li.VERSION_RETIRED)
            self.assertEqual(_refused(RETIRED), li.VERSION_RETIRED)
        self.assertIn("docs/linkedin-api-versions.md", logs.output[0])
        self.assertIn("(500)", li._failure(LinkedInAPIError(500, {})))  # other errors keep their wording

    def test_mock_refuses_retired_versions(self):
        from dev_tools.mock_linkedin.server import retired

        with mock.patch("dev_tools.mock_linkedin.server.datetime") as dt:
            dt.now.return_value.date.return_value = date(2026, 12, 8)
            self.assertFalse(retired("202611"))
            self.assertFalse(retired("202512"))
            self.assertTrue(retired("202511"))


class SiteAddressTests(SimpleTestCase):
    def test_trailing_slash_is_dropped(self):
        """FRONTEND_URL with a slash at the end gave LinkedIn '…app//api/linkedin/callback', which it refused."""
        import importlib
        import os

        try:
            with mock.patch.dict(os.environ, {"FRONTEND_URL": "https://app.example/ "}):
                os.environ.pop("LINKEDIN_REDIRECT_URI", None)  # a local .env may set it; patch.dict restores it
                importlib.reload(conf)
                self.assertEqual(conf.FRONTEND_URL, "https://app.example")
                self.assertEqual(conf.LINKEDIN_REDIRECT_URI, "https://app.example/api/linkedin/callback")
        finally:
            importlib.reload(conf)
