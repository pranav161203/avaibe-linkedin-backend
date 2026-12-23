"""Connecting a page to LinkedIn: the sign-in round trip, choosing the page, tokens at rest, renewing them, syncing in
the background and who may do what. LinkedIn is replaced by a small fake (httpx.MockTransport)."""

import io
import json
import os
from datetime import datetime, timedelta, timezone
from unittest import mock
from urllib.parse import parse_qs, urlparse

import httpx
from cryptography.fernet import Fernet
from django.test import TestCase
from rest_framework.test import APIClient

from apps.ingestion.services.sync import SyncResult, export_twin, post_format, sync_company
from apps.linkedin_client.community_api import LinkedInAPIError
from apps.linkedin_connect.services import connection as li
from common.constants.linkedin import SYNC_FAILED, SYNC_OK, SYNC_RUNNING
from common.timeutil import now_utc
from core.models import AuthFlow, PageConnection, Post
from tests.factories import make_account, sign_in, test_company

ENV = {"LINKEDIN_CLIENT_ID": "client-id", "LINKEDIN_CLIENT_SECRET": "client-secret", "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode()}
ORG, OTHER = "urn:li:organization:111", "urn:li:organization:222"


class FakeLinkedIn:
    """Answers the OAuth token endpoint, organizationAcls and organizationsLookup; records what it was asked."""

    def __init__(self, pages=(ORG,)):
        self.pages = list(pages)
        self.token_requests: list[dict] = []
        self.refresh_fails = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/oauth/v2/accessToken"):
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.token_requests.append(form)
            if form["grant_type"] == "refresh_token" and self.refresh_fails:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "expired"})
            if form["grant_type"] == "authorization_code" and form.get("code") != "good-code":
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "bad code"})
            return httpx.Response(
                200,
                json={
                    "access_token": f"token-{len(self.token_requests)}",
                    "expires_in": 5184000,
                    "refresh_token": "refresh-1",
                    "refresh_token_expires_in": 31536000,
                    "scope": "r_organization_social,rw_organization_admin,w_organization_social",
                },
            )
        if path.endswith("/oauth/v2/introspectToken"):
            token = parse_qs(request.content.decode())["token"][0]
            if not token.startswith("generated-"):
                return httpx.Response(200, json={"active": False, "status": "revoked"})
            days = 365 if "refresh" in token else 50
            return httpx.Response(
                200,
                json={
                    "active": True,
                    "status": "active",
                    "scope": "r_organization_social,rw_organization_admin",
                    "expires_at": int((now_utc() + timedelta(days=days)).timestamp()),
                },
            )
        if path.endswith("/rest/organizationAcls"):
            return httpx.Response(
                200,
                json={
                    "elements": [{"organization": p, "role": "ADMINISTRATOR", "state": "APPROVED"} for p in self.pages]
                    + [{"organization": "urn:li:organization:999", "role": "RECRUITING_POSTER", "state": "APPROVED"}],
                    "paging": {"links": []},
                },
            )
        if path.endswith("/rest/organizationsLookup"):
            ids = request.url.params["ids"].removeprefix("List(").removesuffix(")").split(",")
            return httpx.Response(200, json={"results": {i: {"localizedName": f"Page {i}"} for i in ids}})
        return httpx.Response(404, json={"message": "not faked"})


class PageConnectionTests(TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, ENV)
        env.start()
        self.addCleanup(env.stop)
        self.fake = FakeLinkedIn()
        real = httpx.Client
        client = mock.patch("httpx.Client", side_effect=lambda *a, **kw: real(transport=httpx.MockTransport(self.fake)))
        client.start()
        self.addCleanup(client.stop)
        # Syncs run inline instead of in a thread, with the page data sync itself faked
        self.synced: list[int] = []
        self.kinds: list[str] = []
        launch = mock.patch.object(li, "launch", side_effect=li.run_sync)
        launch.start()
        self.addCleanup(launch.stop)
        sync = mock.patch.object(li, "sync_company", side_effect=self._fake_sync)
        sync.start()
        self.addCleanup(sync.stop)

        from core.models import Company, User

        self.company = test_company()
        self.acc = make_account(name="Test Co", kind="company")
        self.owner = User.objects.create_user("owner@test.example", company=self.company)
        self.admin = User.objects.create_user("admin@test.example", company=self.company)
        Company.objects.filter(id=self.company.id).update(super_admin=self.owner)

    def _fake_sync(self, account, api, full=True):
        """Stands in for the page data sync: counts calls on the client like the real one."""
        self.synced.append(account.id)
        self.kinds.append("full" if full else "quick")
        n = 30 if full else 3
        api.calls += n
        api.by_endpoint["posts"] += n
        return SyncResult(account.name, full=full, calls=n, posts_created=2)

    def client_for(self, user) -> APIClient:
        return sign_in(APIClient(), user)

    def connect(self, user=None, code="good-code", **extra) -> tuple[str, dict]:
        """Start as `user`, come back from LinkedIn; returns (where the browser lands, its query)."""
        r = self.client_for(user or self.owner).post(f"/api/v1/accounts/{self.acc.id}/linkedin/connect")
        self.assertEqual(r.status_code, 200, r.content)
        url = urlparse(r.json()["url"])
        q = parse_qs(url.query)
        self.assertEqual(q["scope"], ["r_organization_social rw_organization_admin w_organization_social"])
        back = {"state": q["state"][0], "code": code, **extra}
        with self.captureOnCommitCallbacks(execute=True):
            r = APIClient().get("/api/linkedin/callback", back)  # no sign-in needed: the state proves who started
        self.assertEqual(r.status_code, 302)
        landed = urlparse(r["Location"])
        self.acc.refresh_from_db()
        return landed.path, {k: v[0] for k, v in parse_qs(landed.query).items()}

    def test_connect_links_the_only_page_and_syncs(self):
        path, q = self.connect()
        self.assertEqual((path, q["linkedin"]), ("/settings", "connected"))
        self.acc.refresh_from_db()
        self.assertEqual(self.acc.linkedin_urn, ORG)
        conn = PageConnection.objects.get(account=self.acc)
        self.assertNotIn("token-1", conn.access_token_enc)  # encrypted at rest
        self.assertEqual(li.decrypt(conn.access_token_enc), "token-1")
        self.assertEqual(self.synced, [self.acc.id])
        status = self.client_for(self.admin).get(f"/api/v1/accounts/{self.acc.id}/linkedin").json()
        self.assertEqual((status["connected"], status["sync_status"], status["sync_summary"]["posts_created"]), (True, SYNC_OK, 2))
        self.assertNotIn("token-1", json.dumps(status))  # no token reaches the browser
        self.assertFalse(AuthFlow.objects.exists())  # the attempt is used once
        self.assertTrue(status["can_post"])  # LinkedIn allowed posting as the page

    def test_several_pages_are_chosen_from(self):
        self.fake.pages = [ORG, OTHER]
        _, q = self.connect()
        self.assertEqual(q["linkedin"], "choose")
        status = self.client_for(self.owner).get(f"/api/v1/accounts/{self.acc.id}/linkedin").json()
        self.assertEqual([c["name"] for c in status["choices"]], ["Page 111", "Page 222"])
        self.assertEqual(self.synced, [])
        r = self.client_for(self.owner).post(f"/api/v1/accounts/{self.acc.id}/linkedin/page", {"urn": "urn:li:organization:999"}, format="json")
        self.assertEqual(r.status_code, 400)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client_for(self.owner).post(f"/api/v1/accounts/{self.acc.id}/linkedin/page", {"urn": OTHER}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.acc.refresh_from_db()
        self.assertEqual((self.acc.linkedin_urn, self.synced), (OTHER, [self.acc.id]))

    def test_a_member_who_doesnt_manage_the_linked_page_is_refused(self):
        self.acc.linkedin_urn = OTHER
        self.acc.save()
        _, q = self.connect()
        self.assertIn("isn't an admin", q["linkedin_error"])
        self.assertFalse(PageConnection.objects.exists())

    def test_failed_returns(self):
        _, q = self.connect(code="bad-code")
        self.assertIn("refused", q["linkedin_error"])
        _, q = self.connect(error="user_cancelled_authorize")
        self.assertEqual(q["linkedin_error"], "Connecting was cancelled.")
        r = APIClient().get("/api/linkedin/callback", {"state": "made-up", "code": "good-code"})
        self.assertIn("linkedin_error", r["Location"])
        # A state can't be reused, and an old one has expired
        self.client_for(self.owner).post(f"/api/v1/accounts/{self.acc.id}/linkedin/connect")
        AuthFlow.objects.update(created_at=now_utc() - timedelta(minutes=11))
        state = AuthFlow.objects.get().state
        self.assertIn("took+too+long", APIClient().get("/api/linkedin/callback", {"state": state, "code": "good-code"})["Location"])

    def test_who_may_do_what(self):
        admin = self.client_for(self.admin)
        self.assertEqual(admin.post(f"/api/v1/accounts/{self.acc.id}/linkedin/connect").status_code, 403)
        self.connect()
        self.assertEqual(admin.delete(f"/api/v1/accounts/{self.acc.id}/linkedin").status_code, 403)
        # Admins may press Sync, at most once an hour per page (connecting has just synced it)
        sync_url = f"/api/v1/accounts/{self.acc.id}/linkedin/sync"
        r = admin.post(sync_url, {}, format="json")
        self.assertEqual(r.status_code, 429)
        self.assertIn("less than an hour ago", r.json()["detail"])
        PageConnection.objects.update(sync_started_at=now_utc() - timedelta(minutes=61))
        self.assertEqual(admin.post(sync_url, {}, format="json").status_code, 200)
        PageConnection.objects.update(sync_status=SYNC_FAILED)  # a failed sync can be retried at once
        self.assertEqual(admin.post(sync_url, {}, format="json").status_code, 200)
        other = make_account(company=self._other_company(), name="Other", kind="company")
        self.assertEqual(admin.get(f"/api/v1/accounts/{other.id}/linkedin").status_code, 404)
        r = self.client_for(self.owner).delete(f"/api/v1/accounts/{self.acc.id}/linkedin")
        self.assertEqual((r.status_code, r.json()["connected"]), (200, False))

    def _other_company(self):
        from core.models import Company

        return Company.objects.create(name="Other Co", slug="other-co")

    def test_not_configured(self):
        with mock.patch.dict(os.environ, {"LINKEDIN_CLIENT_ID": ""}):
            r = self.client_for(self.owner).post(f"/api/v1/accounts/{self.acc.id}/linkedin/connect")
        self.assertEqual(r.status_code, 503)

    def test_sync_when_due_and_not_twice(self):
        self.connect()
        conn = PageConnection.objects.get()
        self.assertFalse(li.start_sync(self.acc, only_if_due=True))  # just synced
        PageConnection.objects.update(sync_started_at=now_utc() - timedelta(hours=7))
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(li.start_sync(self.acc, only_if_due=True))
        self.assertEqual(len(self.synced), 2)
        PageConnection.objects.update(sync_status=SYNC_RUNNING, sync_started_at=now_utc())
        self.assertFalse(li.start_sync(self.acc))  # one at a time
        PageConnection.objects.update(sync_started_at=now_utc() - timedelta(minutes=20))
        conn.refresh_from_db()
        self.assertEqual(li.status(self.acc)["sync_status"], SYNC_FAILED)  # the server stopped mid-way

    def test_token_is_renewed_and_failures_are_explained(self):
        self.connect()
        PageConnection.objects.update(expires_at=now_utc() + timedelta(days=2))
        with self.captureOnCommitCallbacks(execute=True):
            li.start_sync(self.acc)
        self.assertEqual(self.fake.token_requests[-1]["grant_type"], "refresh_token")
        conn = PageConnection.objects.get()
        self.assertGreater(conn.expires_at, now_utc() + timedelta(days=50))
        self.assertEqual(li.decrypt(conn.access_token_enc), "token-2")

        self.fake.refresh_fails = True
        PageConnection.objects.update(expires_at=now_utc() - timedelta(minutes=1))
        with self.captureOnCommitCallbacks(execute=True):
            li.start_sync(self.acc)
        status = li.status(self.acc)
        self.assertEqual(status["sync_status"], SYNC_FAILED)
        self.assertIn("Connect the page again", status["sync_error"])

        PageConnection.objects.update(expires_at=now_utc() + timedelta(days=30))
        with mock.patch.object(li, "sync_company", side_effect=LinkedInAPIError(429, {"message": "limit"})):
            with self.captureOnCommitCallbacks(execute=True):
                li.start_sync(self.acc)
        self.assertIn("daily limit", li.status(self.acc)["sync_error"])

    def test_tokens_from_the_token_generator(self):
        from django.core.management import CommandError, call_command

        with mock.patch("apps.linkedin_connect.management.commands.linkedin_tokens.getpass", side_effect=["generated-access", "generated-refresh"]):
            call_command("linkedin_tokens", account=self.acc.id, stdout=io.StringIO())
        conn = PageConnection.objects.get(account=self.acc)
        self.assertEqual(li.decrypt(conn.access_token_enc), "generated-access")
        self.assertEqual((conn.expires_at - now_utc()).days, 49)
        self.assertEqual((conn.refresh_expires_at - now_utc()).days, 364)
        self.acc.refresh_from_db()
        self.assertEqual((self.acc.linkedin_urn, self.synced, li.status(self.acc)["sync_status"]), (ORG, [self.acc.id], SYNC_OK))
        with mock.patch("apps.linkedin_connect.management.commands.linkedin_tokens.getpass", side_effect=["old-token", ""]):
            with self.assertRaisesMessage(CommandError, "isn't active"):
                call_command("linkedin_tokens", account=self.acc.id, stdout=io.StringIO())

    def test_one_full_sync_a_day_and_every_call_counted(self):
        from apps.linkedin_connect.services import usage as linkedin_usage
        from core.models import SyncRun

        self.connect()
        with self.captureOnCommitCallbacks(execute=True):
            li.start_sync(self.acc)
        self.assertEqual(self.kinds, ["full", "quick"])  # the first of the day is full, the next quick
        connect_run = SyncRun.objects.get(kind="connect")
        self.assertEqual((connect_run.calls, connect_run.by_endpoint), (2, {"organizationAcls": 1, "organizationsLookup": 1}))
        self.assertEqual(linkedin_usage.calls_today(), 2 + 30 + 3)
        # A new UTC day: full again
        PageConnection.objects.update(last_full_sync_at=linkedin_usage.day_start() - timedelta(minutes=1))
        with self.captureOnCommitCallbacks(execute=True):
            li.start_sync(self.acc)
        self.assertEqual(self.kinds[-1], "full")

        usage = self.client_for(self.admin).get("/api/v1/linkedin/usage").json()
        self.assertEqual((usage["calls_today"], usage["limit"], usage["paused"]), (65, 500, False))
        self.assertEqual((usage["last_sync"]["calls"], usage["last_sync"]["ok"]), (30, True))
        self.assertEqual((len(usage["days"]), usage["days"][-1]["calls"]), (30, 65))
        # The limits are per app: another company's calls count too, but its syncs never show as this company's
        other = make_account(company=self._other_company(), name="Other", kind="company")
        SyncRun.objects.create(account=other, kind="full", trigger="auto", status="ok", started_at=now_utc(), calls=100)
        usage = self.client_for(self.owner).get("/api/v1/linkedin/usage").json()
        self.assertEqual((usage["calls_today"], usage["last_sync"]["page"]), (165, "Test Co"))

    def test_daily_limits_stop_syncing(self):
        from core.models import SyncRun

        self.connect()
        PageConnection.objects.update(sync_started_at=now_utc() - timedelta(hours=7), sync_status="ok")
        # Over the app's budget for automatic syncs: only manual ones run
        with mock.patch("apps.linkedin_connect.services.usage.AUTO_SYNC_DAILY_CALLS", 10):
            self.assertFalse(li.start_sync(self.acc, only_if_due=True))
            with self.captureOnCommitCallbacks(execute=True):
                self.assertTrue(li.start_sync(self.acc))
        # LinkedIn refused a call today: nothing runs until midnight UTC
        SyncRun.objects.filter(kind="quick").update(throttled=1)
        PageConnection.objects.update(sync_started_at=now_utc() - timedelta(hours=7), sync_status="ok")
        self.assertFalse(li.start_sync(self.acc, only_if_due=True))
        r = self.client_for(self.admin).post(f"/api/v1/accounts/{self.acc.id}/linkedin/sync", {}, format="json")
        self.assertEqual(r.status_code, 429)
        usage = self.client_for(self.admin).get("/api/v1/linkedin/usage").json()
        self.assertEqual((usage["paused"], usage["throttled"]), (True, True))


class ExportTwinTests(TestCase):
    def test_an_exported_post_is_found_by_date_and_caption(self):
        acc = make_account(name="Test Co", kind="company")
        caption = "Sometimes, growth doesn't need more people. It needs better systems. #BusinessAutomation"
        exported = Post.objects.create(
            account=acc,
            post_url="https://www.linkedin.com/feed/update/urn:li:activity:1",
            caption=caption,
            published_at=datetime(2026, 11, 10, 8, tzinfo=timezone.utc),
            time_known=False,
            format="image",
        )
        api_time = datetime(2026, 11, 10, 14, 32, tzinfo=timezone.utc)
        self.assertEqual(export_twin(acc, api_time, caption.replace("#", "\n#")), exported)
        self.assertIsNone(export_twin(acc, api_time + timedelta(days=5), caption))
        self.assertIsNone(export_twin(acc, api_time, "Something else entirely, about schools and their timetables"))
        exported.time_known = True
        exported.save()
        self.assertIsNone(export_twin(acc, api_time, caption))  # already from the API


class PostFormatTests(TestCase):
    def test_formats_from_linkedin_content(self):
        cases = [
            (None, "text"),
            ({"media": {"id": "urn:li:image:1"}}, "image"),
            ({"multiImage": {"images": []}}, "image"),
            ({"media": {"id": "urn:li:video:1"}}, "video"),
            ({"media": {"id": "urn:li:document:1"}}, "carousel"),
            ({"poll": {}}, "poll"),
            ({"article": {"source": "https://example.com/blog"}}, "newsletter"),  # a shared link: "Article"
            ({"reference": {"id": "urn:li:linkedInArticle:1"}}, "newsletter"),  # a newsletter edition
            ({"reference": {"id": "urn:li:event:1"}}, "text"),
        ]
        for content, fmt in cases:
            self.assertEqual(post_format(content), fmt, content)

    def test_a_format_set_by_the_team_survives_a_sync(self):
        acc = make_account(name="Test Co", kind="company")
        acc.linkedin_urn = "urn:li:organization:1"
        acc.save()
        now = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
        item = {
            "id": "urn:li:ugcPost:1",
            "commentary": "This newsletter explores something new",
            "publishedAt": int((now - timedelta(days=3)).timestamp() * 1000),
            "content": {"reference": {"id": "urn:li:linkedInArticle:1"}},
        }

        class StubAPI:
            calls = 0

            def get(self, path, query=""):
                self.calls += 1
                return {"elements": [item] if path == "/rest/posts" else []}

        sync_company(acc, StubAPI(), now=now, full=False)
        post = Post.objects.get(linkedin_post_id="urn:li:ugcPost:1")
        self.assertEqual(post.format, "newsletter")
        post.format = "video"
        post.save()
        sync_company(acc, StubAPI(), now=now, full=False)
        post.refresh_from_db()
        self.assertEqual(post.format, "video")


class DeletedOnLinkedInTests(TestCase):
    """A post deleted on LinkedIn is marked by the next sync, hidden in the app, and keeps its stored numbers."""

    NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)

    def setUp(self):
        from core.models import User

        self.acc = make_account(name="Test Co", kind="company", linkedin_urn="urn:li:organization:1")
        self.items = [self._item(n, days_ago=n) for n in (1, 2, 3, 4)]
        self.user = User.objects.create_user("owner@test.example", company=self.acc.company)

    def _item(self, n, days_ago):
        return {
            "id": f"urn:li:share:{n}",
            "commentary": f"Post number {n}",
            "publishedAt": int((self.NOW - timedelta(days=days_ago)).timestamp() * 1000),
        }

    def _sync(self, items, full=False, now=None):
        class StubAPI:
            calls = 0
            asked: list[str] = []

            def get(self, path, query=""):
                self.calls += 1
                self.asked.append(query)
                return {"elements": items if path == "/rest/posts" else []}

        api = StubAPI()
        return sync_company(self.acc, api, now=now or self.NOW, full=full), api

    def _shown(self):
        res = sign_in(APIClient(), self.user).get(f"/api/v1/posts?account_id={self.acc.id}")
        return sorted(p["post_url"].rsplit(":", 1)[-1].strip("/") for p in res.json())

    def test_a_post_missing_from_linkedin_is_hidden_and_keeps_its_numbers(self):
        from apps.analytics.services import performance
        from core.models import Snapshot

        self._sync(self.items)
        gone = Post.objects.get(linkedin_post_id="urn:li:share:2")
        kept = Snapshot.objects.filter(post=gone).count()
        later = self.NOW + timedelta(hours=7)
        res, api = self._sync([i for i in self.items if i["id"] != "urn:li:share:2"], now=later)
        gone.refresh_from_db()
        self.assertEqual((res.posts_deleted, gone.deleted_on_linkedin_at), (1, later))
        self.assertEqual(self._shown(), ["1", "3", "4"])
        self.assertNotIn(gone.id, [p.id for p in performance.load_posts(self.acc.id)])
        self.assertEqual(Snapshot.objects.filter(post=gone).count(), kept)  # no zero numbers saved for it
        self.assertFalse(any("urn%3Ali%3Ashare%3A2" in q for q in api.asked))  # its numbers aren't asked for

    def test_only_posts_the_listing_covers_and_not_on_an_empty_answer(self):
        self._sync(self.items)
        old = Post.objects.get(linkedin_post_id="urn:li:share:4")
        res, _ = self._sync(self.items[:2])  # a short listing (quick sync): older posts aren't judged
        self.assertEqual(res.posts_deleted, 0)
        res, _ = self._sync([])
        self.assertEqual(res.posts_deleted, 0)
        old.refresh_from_db()
        self.assertIsNone(old.deleted_on_linkedin_at)

    def test_a_brand_new_post_is_not_marked_and_a_post_that_comes_back_is_shown_again(self):
        self._sync(self.items)
        Post.objects.create(
            account=self.acc,
            linkedin_post_id="urn:li:share:9",
            post_url="https://www.linkedin.com/feed/update/urn:li:share:9/",
            published_at=self.NOW - timedelta(minutes=10),
            format="text",
        )
        self._sync([i for i in self.items if i["id"] != "urn:li:share:3"])
        self.assertEqual(self._shown(), ["1", "2", "4", "9"])
        self._sync(self.items)
        self.assertEqual(self._shown(), ["1", "2", "3", "4", "9"])
