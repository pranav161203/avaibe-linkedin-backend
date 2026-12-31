"""Post now: the app posts a planned post on the company page through LinkedIn's Posts API (a fake here,
httpx.MockTransport), then tracks it in Data under the draft's ID."""

import json
import os
import tempfile
from pathlib import Path
from unittest import mock

import httpx
from cryptography.fernet import Fernet
from django.test import TestCase
from rest_framework.test import APIClient

from apps.linkedin_connect.services import connection as li
from apps.publishing.services import text_to_little
from common.timeutil import now_utc
from core.models import LinkedInName, PageAudience, PageConnection, PlannedPost, Post, SyncRun
from tests.factories import as_owner, make_account

ENV = {"LINKEDIN_CLIENT_ID": "client-id", "LINKEDIN_CLIENT_SECRET": "client-secret", "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode()}
ORG = "urn:li:organization:111"
POSTING = "r_organization_social rw_organization_admin w_organization_social"


class FakePostsAPI:
    """LinkedIn's image upload and Posts API: records what was sent; `fail` makes the post call answer with that status."""

    def __init__(self):
        self.posts: list[dict] = []
        self.uploads: list[bytes] = []
        self.images = 0
        self.fail: int | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/rest/images") and request.url.params.get("action") == "initializeUpload":
            self.images += 1
            n = self.images
            return httpx.Response(200, json={"value": {"uploadUrl": f"https://upload.example/img-{n}", "image": f"urn:li:image:C{n}"}})
        if request.url.host == "upload.example":
            self.uploads.append(request.content)
            return httpx.Response(201)
        if path.endswith("/rest/posts") and request.method == "POST":
            if self.fail:
                return httpx.Response(self.fail, json={"message": "Not allowed"})
            self.posts.append(json.loads(request.content))
            return httpx.Response(201, headers={"x-restli-id": f"urn:li:share:70000000000000000{len(self.posts)}"})
        return httpx.Response(404, json={"message": "not faked"})


class PostNowTests(TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, ENV)
        env.start()
        self.addCleanup(env.stop)
        self.fake = FakePostsAPI()
        real = httpx.Client
        client = mock.patch("httpx.Client", side_effect=lambda *a, **kw: real(transport=httpx.MockTransport(self.fake)))
        client.start()
        self.addCleanup(client.stop)
        uploads = Path(tempfile.mkdtemp())
        for mod in ("apps.publishing.services", "apps.content.services.planner"):
            p = mock.patch(f"{mod}.UPLOAD_DIR", uploads)
            p.start()
            self.addCleanup(p.stop)
        (uploads / "pic.png").write_bytes(b"png-bytes")
        (uploads / "pic2.jpg").write_bytes(b"jpg-bytes")
        self.acc = make_account(name="Page", kind="company", linkedin_urn=ORG)
        self.conn = PageConnection(account=self.acc, connected_at=now_utc())
        li._store_tokens(self.conn, {"access_token": "tok", "expires_in": 5184000, "scope": POSTING.replace(" ", ",")})
        self.conn.save()
        self.client = APIClient()

    def planned(self, **fields) -> PlannedPost:
        return PlannedPost.objects.create(account=self.acc, caption="New term starts #Education (apply now)", goal="brand", **fields)

    def post_now(self, p: PlannedPost):
        return self.client.post(f"/api/v1/planner/{p.id}/publish")

    def test_text_post_goes_out_and_is_tracked(self):
        p = self.planned()
        with as_owner():
            r = self.post_now(p)
        self.assertEqual(r.status_code, 200, r.content)
        [sent] = self.fake.posts
        self.assertEqual(sent["author"], ORG)
        self.assertEqual(sent["commentary"], "New term starts {hashtag|\\#|Education} \\(apply now\\)")
        self.assertEqual((sent["visibility"], sent["lifecycleState"]), ("PUBLIC", "PUBLISHED"))
        self.assertNotIn("content", sent)
        p.refresh_from_db()
        self.assertEqual((p.status, p.linkedin_urn), ("published", "urn:li:share:700000000000000001"))
        self.assertIsNotNone(p.approved_at)  # approved on the way
        post = Post.objects.get(ref=p.ref)  # tracked under the draft's own ID
        self.assertEqual(
            (post.linkedin_post_id, post.format, post.post_url),
            ("urn:li:share:700000000000000001", "text", "https://www.linkedin.com/feed/update/urn:li:share:700000000000000001/"),
        )
        self.assertEqual(SyncRun.objects.get().kind, "publish")  # the calls count against the daily budget
        with as_owner():
            self.assertEqual(self.post_now(p).status_code, 409)  # never twice

    def test_image_link_and_poll(self):
        img = self.planned(format="image", images=[{"file": "pic.png", "alt": "Students"}])
        link = self.planned(format="article", details={"link": "https://example.com/term", "title": "Term dates"})
        poll = self.planned(format="poll", details={"question": "Best day?", "options": ["Mon", "Fri"], "duration": "3d"})
        with as_owner():
            for p in (img, link, poll):
                self.assertEqual(self.post_now(p).status_code, 200)
        self.assertEqual(self.fake.uploads, [b"png-bytes"])
        content = [s["content"] for s in self.fake.posts]
        self.assertEqual(content[0], {"media": {"id": "urn:li:image:C1", "altText": "Students"}})
        self.assertEqual(content[1], {"article": {"source": "https://example.com/term", "title": "Term dates"}})
        self.assertEqual(
            content[2]["poll"], {"question": "Best day?", "options": [{"text": "Mon"}, {"text": "Fri"}], "settings": {"duration": "THREE_DAYS"}}
        )

    def test_several_images_make_a_multi_image_post(self):
        p = self.planned(format="image", images=[{"file": "pic2.jpg", "alt": None}, {"file": "pic.png", "alt": "Campus"}])
        with as_owner():
            self.assertEqual(self.post_now(p).status_code, 200)
        self.assertEqual(self.fake.uploads, [b"jpg-bytes", b"png-bytes"])  # in posting order
        [sent] = self.fake.posts
        self.assertEqual(sent["content"], {"multiImage": {"images": [{"id": "urn:li:image:C1"}, {"id": "urn:li:image:C2", "altText": "Campus"}]}})
        self.assertEqual(Post.objects.get(ref=p.ref).format, "image")

    def test_a_targeted_post_goes_only_to_matching_followers(self):
        from datetime import date

        day = date(2026, 12, 1)
        for name, count in (("United Arab Emirates", 1041), ("India", 2975), ("Georgia", 12)):
            PageAudience.objects.create(account=self.acc, as_of=day, audience="followers", total=4701, dimension="country", value=name, count=count)
        PageAudience.objects.create(account=self.acc, as_of=day, audience="followers", total=4701, dimension="location", value="Dubai", count=900)
        for dim, name, count in (("seniority", "Senior", 1480), ("seniority", "Manager", 315), ("industry", "Education", 150)):
            PageAudience.objects.create(account=self.acc, as_of=day, audience="followers", total=4701, dimension=dim, value=name, count=count)
        LinkedInName.objects.bulk_create(
            [
                LinkedInName(kind="geo", code="104305776", name="United Arab Emirates"),
                LinkedInName(kind="geo", code="102713980", name="India"),
                # The country and the US state share a name: left out rather than guessed
                LinkedInName(kind="geo", code="106315325", name="Georgia"),
                LinkedInName(kind="geo", code="103950076", name="Georgia"),
                LinkedInName(kind="seniorities", code="4", name="Senior"),
                LinkedInName(kind="seniorities", code="5", name="Manager"),
                LinkedInName(kind="industries", code="69", name="Education"),
            ]
        )
        with as_owner():
            r = self.client.get(f"/api/v1/accounts/{self.acc.id}/targets")
            self.assertEqual(
                r.json(),
                {
                    "followers": 4701,
                    "geos": [
                        {"code": "102713980", "name": "India", "followers": 2975},
                        {"code": "104305776", "name": "United Arab Emirates", "followers": 1041},
                    ],
                    "industries": [{"code": "69", "name": "Education", "followers": 150}],
                    "seniorities": [{"code": "4", "name": "Senior", "followers": 1480}, {"code": "5", "name": "Manager", "followers": 315}],
                },
            )
            body = {"account_id": self.acc.id, "caption": "Open day", "goal": "brand", "target_geos": ["104305776"], "target_seniorities": ["4", "5"]}
            made = self.client.post("/api/v1/planner", body, format="json").json()
            self.assertEqual(made["target_geos"], [{"code": "104305776", "name": "United Arab Emirates"}])
            self.assertEqual(made["target_seniorities"], [{"code": "4", "name": "Senior"}, {"code": "5", "name": "Manager"}])
            self.assertEqual(made["target_industries"], [])
            bad = self.client.post("/api/v1/planner", {**body, "target_geos": ["106315325"]}, format="json")
            self.assertEqual((bad.status_code, bad.json()["detail"][0]["loc"]), (422, ["target_geos"]))
            bad = self.client.post("/api/v1/planner", {**body, "target_industries": ["4"]}, format="json")
            self.assertEqual(bad.json()["detail"][0], {"loc": ["target_industries"], "msg": "Choose from the page's follower industries"})
            self.assertEqual(self.client.post(f"/api/v1/planner/{made['id']}/publish").status_code, 200)
        [sent] = self.fake.posts
        self.assertEqual(
            sent["distribution"]["targetEntities"],
            [{"geoLocations": ["urn:li:geo:104305776"], "seniorities": ["urn:li:seniority:4", "urn:li:seniority:5"]}],
        )

        # A country already on a post stays valid after the follower list changes; clearing it posts to everyone
        p = self.planned(target_geos=[{"code": "999", "name": "Elsewhere"}], target_industries=[{"code": "96", "name": "IT Services"}])
        with as_owner():
            r = self.client.put(
                f"/api/v1/planner/{p.id}",
                {"account_id": self.acc.id, "caption": "x", "goal": "brand", "target_geos": ["999"], "target_industries": ["96"]},
                format="json",
            )
            self.assertEqual(r.json()["target_geos"], [{"code": "999", "name": "Elsewhere"}])
            self.assertEqual(r.json()["target_industries"], [{"code": "96", "name": "IT Services"}])
            r = self.client.put(f"/api/v1/planner/{p.id}", {"account_id": self.acc.id, "caption": "x", "goal": "brand"}, format="json")
            self.assertEqual(r.json()["target_geos"], [])

    def test_a_missing_image_file_stops_the_post(self):
        p = self.planned(format="image", images=[{"file": "pic.png", "alt": None}, {"file": "gone.png", "alt": None}])
        with as_owner():
            r = self.post_now(p)
        self.assertEqual(r.status_code, 409)
        self.assertIn("missing", r.json()["detail"])
        self.assertEqual(self.fake.posts, [])

    def test_refusals_leave_the_post_unposted(self):
        video = self.planned(format="video")
        p = self.planned()
        with as_owner():
            self.assertIn("by hand", self.post_now(video).json()["detail"])
            self.fake.fail = 403
            r = self.post_now(p)
            self.assertEqual(r.status_code, 502)
            self.assertIn("admin", r.json()["detail"])
            self.fake.fail = 500
            self.assertIn("Check the page on LinkedIn", self.post_now(p).json()["detail"])
            # A connection made before posting was allowed must be connected again
            self.fake.fail = None
            PageConnection.objects.filter(id=self.conn.id).update(scopes="r_organization_social rw_organization_admin")
            self.assertIn("Connect the page again", self.post_now(p).json()["detail"])
        p.refresh_from_db()
        self.assertEqual(p.status, "draft")
        self.assertFalse(Post.objects.exists())

    def test_little_text(self):
        self.assertEqual(
            text_to_little("Hi @all [1] *new* #AI_2026 # 50% <b>"), "Hi \\@all \\[1\\] \\*new\\* {hashtag|\\#|AI\\_2026} \\# 50% \\<b\\>"
        )


class ScheduledPostingTests(TestCase):
    """Approved posts set to post automatically go out when the outside timer calls; each is tried once only, so a
    post can never go out twice."""

    setUp = PostNowTests.setUp
    planned = PostNowTests.planned

    def scheduled(self, minutes: int = 60, **fields) -> PlannedPost:
        from datetime import timedelta

        p = self.planned(scheduled_at=now_utc() + timedelta(minutes=minutes), **fields)
        with as_owner():
            r = self.client.post(f"/api/v1/planner/{p.id}/approve", {"auto": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["auto_publish"])
        return PlannedPost.objects.get(id=p.id)

    def due(self, p: PlannedPost, minutes_ago: int = 2) -> None:
        from datetime import timedelta

        PlannedPost.objects.filter(id=p.id).update(scheduled_at=now_utc() - timedelta(minutes=minutes_ago))

    def run_timer(self) -> dict:
        from apps.publishing.services import publish_due

        return publish_due()

    def test_due_post_goes_out_once(self):
        later = self.scheduled(minutes=120)
        p = self.scheduled()
        self.due(p)
        self.assertEqual(self.run_timer(), {"posted": 1, "failed": 0, "missed": 0})
        p.refresh_from_db()
        self.assertEqual(p.status, "published")
        self.assertEqual(p.post.notes, "Posted by the app at its planned time")
        self.assertEqual(SyncRun.objects.get().trigger, "auto")
        self.assertEqual(self.run_timer(), {"posted": 0, "failed": 0, "missed": 0})  # never twice
        self.assertEqual(len(self.fake.posts), 1)
        later.refresh_from_db()
        self.assertEqual(later.status, "approved")  # not due yet

    def test_only_what_the_app_can_post_and_only_in_the_future(self):
        from datetime import timedelta

        with as_owner():
            past = self.planned(scheduled_at=now_utc() - timedelta(minutes=5))
            r = self.client.post(f"/api/v1/planner/{past.id}/approve", {"auto": True, "now": True}, format="json")
            self.assertEqual(r.status_code, 400)
            carousel = self.planned(format="carousel", scheduled_at=now_utc() + timedelta(hours=1))
            r = self.client.post(f"/api/v1/planner/{carousel.id}/approve", {"auto": True}, format="json")
            self.assertEqual(r.status_code, 409)
            self.assertIn("by hand", r.json()["detail"])

    def test_a_late_timer_does_not_post(self):
        p = self.scheduled()
        self.due(p, minutes_ago=45)  # the timer was down
        self.assertEqual(self.run_timer(), {"posted": 0, "failed": 0, "missed": 1})
        p.refresh_from_db()
        self.assertEqual((p.status, p.auto_publish), ("approved", False))
        self.assertIn("timer didn't run", p.publish_error)
        self.assertEqual(self.fake.posts, [])

    def test_a_refusal_is_shown_and_not_retried(self):
        p = self.scheduled()
        self.due(p)
        self.fake.fail = 403
        self.assertEqual(self.run_timer(), {"posted": 0, "failed": 1, "missed": 0})
        p.refresh_from_db()
        self.assertFalse(p.auto_publish)
        self.assertIn("admin", p.publish_error)
        self.fake.fail = None
        self.assertEqual(self.run_timer()["posted"], 0)
        with as_owner():  # the team decides: Post now still works
            self.assertEqual(self.client.post(f"/api/v1/planner/{p.id}/publish").status_code, 200)

    def test_post_now_and_the_timer_cannot_both_post(self):
        p = self.scheduled()
        with as_owner():
            self.assertEqual(self.client.post(f"/api/v1/planner/{p.id}/publish").status_code, 200)
        self.due(p)
        self.assertEqual(self.run_timer()["posted"], 0)  # Post now took it from the timer

        q = self.scheduled()
        PlannedPost.objects.filter(id=q.id).update(publish_attempted_at=now_utc())  # the timer is posting it
        with as_owner():
            r = self.client.post(f"/api/v1/planner/{q.id}/publish")
            self.assertEqual(r.status_code, 409)
            self.assertIn("right now", r.json()["detail"])
            r = self.client.put(f"/api/v1/planner/{q.id}", {"account_id": self.acc.id, "caption": "Changed", "goal": "brand"}, format="json")
            self.assertEqual(r.status_code, 409)
        self.assertEqual(len(self.fake.posts), 1)

    def test_an_edit_turns_it_off(self):
        p = self.scheduled()
        with as_owner():
            r = self.client.put(f"/api/v1/planner/{p.id}", {"account_id": self.acc.id, "caption": "Changed", "goal": "brand"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["status"], r.json()["auto_publish"]), ("draft", False))

    def test_timer_address_needs_the_token(self):
        url = "/api/linkedin/scheduled"
        with mock.patch.dict(os.environ, {"SCHEDULER_TOKEN": ""}):
            self.assertEqual(self.client.post(url, HTTP_AUTHORIZATION="Bearer anything").status_code, 403)  # off
        with mock.patch.dict(os.environ, {"SCHEDULER_TOKEN": "timer-secret"}):
            self.assertEqual(self.client.post(url, HTTP_AUTHORIZATION="Bearer wrong").status_code, 403)
            self.assertEqual(self.client.get(url, HTTP_AUTHORIZATION="Bearer timer-secret").status_code, 405)
            r = self.client.post(url, HTTP_AUTHORIZATION="Bearer timer-secret")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"posted": 0, "failed": 0, "missed": 0})
