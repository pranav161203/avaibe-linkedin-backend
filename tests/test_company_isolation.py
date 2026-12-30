"""No company can see or change another company's data through the API.

The test finds every /api/v1/ route that names an object in its path (a page, post, lead, team member...), calls
each method on it as the super admin of company A with the ids of company B's objects, and expects 404 ("not
found", never 403, so nobody can tell which ids exist). Afterwards B's data must be exactly as it was.

Routes are found from the URL configuration, so a new route is covered as soon as it exists: if it takes an id this
test doesn't know, the test fails until the id is added to `b_ids()` below.
"""

import re
from datetime import timedelta

from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.test import APIClient

from apps.accounts.services import tokens
from apps.brand.views.docs import KINDS as DOC_KINDS
from common.timeutil import now_utc
from core.models import (
    Account,
    AIRun,
    AuthSession,
    Company,
    Invitation,
    KnowledgeSource,
    Lead,
    PlannedPost,
    Post,
    Snapshot,
    SuggestionRecord,
    User,
)
from tests.factories import make_account, sign_in

METHODS = ("get", "post", "put", "patch", "delete")
# Path parts that are not an object of another company: a settings section is always the caller's own company's
SAME_FOR_EVERYONE = {"section"}
# Accepting an invitation is for people without a company (A's owner gets 409); checked on its own below
NOT_FOR_COMPANY_MEMBERS = {"api/v1/auth/invitations/<int:invitation_id>/accept"}
PART = re.compile(r"<(?:\w+:)?(\w+)>")  # <int:post_id> -> post_id


def api_routes(patterns=None, prefix=""):
    """(route, view) for every route under api/v1/."""
    for p in patterns if patterns is not None else get_resolver().url_patterns:
        if isinstance(p, URLResolver):
            yield from api_routes(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern) and (prefix + str(p.pattern)).startswith("api/v1/"):
            yield prefix + str(p.pattern), p.callback


class CompanyIsolationTests(TestCase):
    def setUp(self):
        self.a = Company.objects.create(name="Company A", slug="company-a")
        self.owner_a = User.objects.create_user("owner@a.test", "pw-for-tests-1", company=self.a)
        self.a.super_admin = self.owner_a
        self.a.save()
        self.client_a = sign_in(APIClient(), self.owner_a)

        b = Company.objects.create(name="Company B", slug="company-b")
        self.owner_b = User.objects.create_user("owner@b.test", "pw-for-tests-1", company=b)
        b.super_admin = self.owner_b
        b.save()
        self.member_b = User.objects.create_user("member@b.test", "pw-for-tests-1", company=b)
        self.page_b = make_account(company=b, name="B page", kind="company")
        self.post_b = Post.objects.create(account=self.page_b, published_at=now_utc(), caption="B's post")
        Snapshot.objects.create(post=self.post_b, checkpoint="24h", impressions=100, captured_at=now_utc())
        self.planned_b = PlannedPost.objects.create(
            account=self.page_b, caption="B's plan", format="image", images=[{"file": "b-image.png", "alt": None}]
        )
        self.source_b = KnowledgeSource.objects.create(title="B's notes", content="secret", chars=6, company=b)
        self.lead_b = Lead.objects.create(account=self.page_b, received_on="2026-01-01", source="founder_post", company="Client")
        self.run_b = AIRun.objects.create(account=self.page_b, kind="ideas", model="m", result={"ideas": [{"what": "x"}]})
        self.record_b = SuggestionRecord.objects.create(account=self.page_b, key="k", title="t", status="implemented", decided_at=now_utc())
        self.invitation_b = Invitation.objects.create(email="new@b.test", company=b, token_hash="h" * 64, expires_at=now_utc() + timedelta(days=3))
        self.session_b = tokens.start_session(self.owner_b, "password")

    def b_ids(self) -> dict[str, object]:
        """For each path part, company B's object (or a valid value for parts that aren't ids)."""
        return {
            "account_id": self.page_b.id,
            "post_id": self.post_b.id,
            "checkpoint": "24h",
            "planned_id": self.planned_b.id,
            "image_id": "b-image.png",
            "source_id": self.source_b.id,
            "kind": next(iter(DOC_KINDS)),
            "lead_id": self.lead_b.id,
            "run_id": self.run_b.id,
            "record_id": self.record_b.id,
            "user_id": self.member_b.id,
            "invitation_id": self.invitation_b.id,
            "session_id": str(AuthSession.objects.filter(user=self.owner_b).values_list("id", flat=True).first()),
        }

    def state_of_b(self) -> dict:
        """Every row of company B's that a request could touch, field by field."""
        b = self.page_b.company_id
        return {
            "pages": list(Account.objects.filter(company_id=b).values()),
            "posts": list(Post.objects.filter(account__company_id=b).values()),
            "snapshots": list(Snapshot.objects.filter(post__account__company_id=b).values()),
            "planned": list(PlannedPost.objects.filter(account__company_id=b).values()),
            "sources": list(KnowledgeSource.objects.filter(company_id=b).values()),
            "leads": list(Lead.objects.filter(account__company_id=b).values()),
            "runs": list(AIRun.objects.filter(account__company_id=b).values()),
            "records": list(SuggestionRecord.objects.filter(account__company_id=b).values()),
            "users": list(User.objects.filter(company_id=b).values("id", "company_id", "is_active", "password")),
            "invitations": list(Invitation.objects.filter(company_id=b).values()),
            "sessions": list(AuthSession.objects.filter(user__company_id=b).values("id", "revoked_at")),
        }

    def test_every_route_with_an_id_answers_404_for_another_companys_objects(self):
        before = self.state_of_b()
        ids = self.b_ids()
        checked, problems = 0, []
        for route, view in api_routes():
            parts = PART.findall(route)
            if not parts or SAME_FOR_EVERYONE & set(parts) or route in NOT_FOR_COMPANY_MEMBERS:
                continue
            unknown = [p for p in parts if p not in ids]
            if unknown:
                problems.append(f"{route}: add {unknown} to b_ids()")
                continue
            path = "/" + PART.sub(lambda m: str(ids[m.group(1)]), route)
            for method in METHODS:
                if not hasattr(view.cls, method):
                    continue
                r = getattr(self.client_a, method)(path, {}, format="json")
                checked += 1
                if r.status_code != 404:
                    problems.append(f"{method.upper()} {route}: {r.status_code} {r.content[:120]!r}")
        self.maxDiff = None
        self.assertEqual(problems, [])
        self.assertGreater(checked, 40)  # the routes were found
        self.assertEqual(self.state_of_b(), before)

    def test_an_invitation_to_someone_else_cannot_be_accepted(self):
        """B invited new@b.test; a signed-in person without a company, with another email, can't use it."""
        before = self.state_of_b()
        loner = sign_in(APIClient(), User.objects.create_user("loner@c.test", "pw-for-tests-1"))
        r = loner.post(f"/api/v1/auth/invitations/{self.invitation_b.id}/accept", {}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.state_of_b(), before)

    def test_lists_never_include_another_companys_data(self):
        """The lists that take a page as ?account_id= refuse B's page, and the unfiltered lists don't show B's rows."""
        for path in ("/api/v1/posts", "/api/v1/planner", "/api/v1/leads", "/api/v1/analytics/overview", "/api/v1/ai/ideas"):
            r = self.client_a.get(path, {"account_id": self.page_b.id})
            self.assertEqual(r.status_code, 404, path)
        pages = self.client_a.get("/api/v1/accounts").json()
        self.assertNotIn(self.page_b.id, [p["id"] for p in pages])
        sources = self.client_a.get("/api/v1/knowledge").json()
        self.assertNotIn("B's notes", str(sources))
        team = self.client_a.get("/api/v1/team").json()
        self.assertNotIn("b.test", str(team))
