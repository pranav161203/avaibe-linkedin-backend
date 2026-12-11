"""Test data shared by the test modules: the test company and its pages, signing in, LinkedIn export workbooks."""

import io
from contextlib import contextmanager
from datetime import date
from unittest import mock

import openpyxl

EXPORTED = date(2026, 11, 16)


def _xlsx(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


POST_HEADER = [
    "Post title",
    "Post link",
    "Post type",
    "Campaign name",
    "Posted by",
    "Created date",
    "Campaign start date",
    "Campaign end date",
    "Audience",
    "Impressions",
    "Views",
    "Offsite Views",
    "Clicks",
    "Click through rate (CTR)",
    "Likes",
    "Comments",
    "Reposts",
    "Follows",
    "Engagement rate",
    "Content Type",
]


def _post(link: str, created: str, ctype: str, caption: str, impressions: int = 100, views="") -> list:
    return [caption, link, "Organic", "", "Someone", created, "", "", "All followers", impressions, views, "", 5, 0.05, 8, 2, 1, "", 0.16, ctype]


def content_file(posts: list[list]) -> bytes:
    return _xlsx(
        {
            "Metrics": [
                ["Aggregated engagement metrics ... All dates and times are in UTC."],
                [
                    "Date",
                    "Impressions (organic)",
                    "Impressions (sponsored)",
                    "Impressions (total)",
                    "Unique impressions (organic)",
                    "Clicks (organic)",
                    "Clicks (sponsored)",
                    "Clicks (total)",
                    "Reactions (organic)",
                    "Reactions (sponsored)",
                    "Reactions (total)",
                    "Comments (organic)",
                    "Comments (sponsored)",
                    "Comments (total)",
                    "Reposts (organic)",
                    "Reposts (sponsored)",
                    "Reposts (total)",
                ],
                ["11/14/2026", 22, 0, 22, 11, 2, 0, 2, 1, 0, 1, 0, 0, 0, 0, 0, 0],
            ],
            "All posts": [["Engagement metrics for individual posts."], POST_HEADER, *posts],
        }
    )


def sign_in(client, user):
    """Sign a test client in the way the app does: a session plus the access-token cookie."""
    from apps.accounts.auth.cookies import ACCESS_COOKIE
    from apps.accounts.services import tokens

    issued = tokens.start_session(user, "password")
    client.cookies[ACCESS_COOKIE] = issued.access
    return client


def test_company():
    """The company tests work in unless they make their own ("Test Co")."""
    from core.models import Company

    return Company.objects.filter(slug="test-co").first() or Company.objects.create(name="Test Co", slug="test-co")


def make_account(company=None, **fields):
    """A LinkedIn page of the test company (or of `company`): every page belongs to a company."""
    from core.models import Account

    return Account.objects.create(company=company or test_company(), **fields)


@contextmanager
def as_owner(company=None):
    """API calls inside are made by the super admin of a company (default: the test company). Stands in for a
    signed-in browser where the test isn't about sign-in."""
    from apps.accounts.auth import authentication
    from core.models import Company, User

    company = company or test_company()
    email = f"owner@{company.slug}.test"
    owner = User.objects.filter(email=email).first() or User.objects.create_user(email, company=company)
    Company.objects.filter(id=company.id, super_admin__isnull=True).update(super_admin=owner)

    def signed_in(_token):
        return authentication.CurrentUser.from_user(User.objects.select_related("company").get(id=owner.id))

    with mock.patch("apps.accounts.auth.authentication.user_from_token", side_effect=signed_in):
        yield owner
