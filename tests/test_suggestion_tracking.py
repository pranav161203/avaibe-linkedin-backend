"""Suggestion tracking: Implemented / Not implemented are recorded for good, with the page's numbers before and after
and the team's verdict."""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from apps.recommendations.services import decisions as suggestion_decisions
from common.timeutil import now_utc
from core.models import Company, PageDaily, Post, Snapshot, SuggestionDecision, SuggestionRecord, SuggestionSeen
from tests.factories import as_owner, make_account


class SuggestionTrackingTests(TestCase):
    def setUp(self):
        self.acc = make_account(name="Page", kind="company")
        self.client = APIClient()

    def _put(self, key, status, title="Post a video every week", area="content"):
        body = {"account_id": self.acc.id, "key": key, "status": status, "title": title, "area": area}
        return self.client.put("/api/v1/suggestions/decisions", body, format="json")

    def _records(self):
        return self.client.get(f"/api/v1/suggestions/records?account_id={self.acc.id}").json()

    def _post(self, days_ago, impressions):
        p = Post.objects.create(account=self.acc, post_url=f"https://x/{days_ago}-{impressions}", published_at=now_utc() - timedelta(days=days_ago))
        Snapshot.objects.create(post=p, checkpoint="7d", impressions=impressions, reactions=10, captured_at=p.published_at)

    def test_implemented_keeps_numbers_and_verdict(self):
        for d, n in ((5, 100), (12, 300), (40, 999)):  # the 40-day-old post is outside the 30 days before
            self._post(d, n)
        PageDaily.objects.create(account=self.acc, date=(now_utc() - timedelta(days=3)).date(), new_followers=7, page_views=50)
        with as_owner():
            self.assertEqual(self._put("rule:video", "implemented").status_code, 200)
            [r] = self._records()
            self.assertEqual((r["title"], r["status"], r["area"]), ("Post a video every week", "implemented", "content"))
            self.assertEqual((r["before"]["posts"], r["before"]["median_impressions"], r["before"]["new_followers"]), (2, 200, 7))
            self.assertEqual(r["after"]["posts"], 0)
            self.assertFalse(r["measure_complete"])

            # A post after the decision shows in the numbers after
            self._post(0, 500)
            self.assertEqual(self._records()[0]["after"]["median_impressions"], 500)

            # The team's verdict
            res = self.client.put(f"/api/v1/suggestions/records/{r['id']}", {"verdict": "worked", "note": "Reach up"}, format="json")
            self.assertEqual((res.json()["verdict"], res.json()["note"]), ("worked", "Reach up"))
            self.assertEqual(self.client.put(f"/api/v1/suggestions/records/{r['id']}", {"verdict": "maybe"}, format="json").status_code, 422)

            # After the window, the numbers are complete
            SuggestionRecord.objects.filter(id=r["id"]).update(decided_at=now_utc() - timedelta(days=31))
            self.assertTrue(self._records()[0]["measure_complete"])

    def test_rounds_undo_and_later(self):
        with as_owner():
            self._put("rule:a", "not_implemented")
            [r] = self._records()
            self.assertIsNone(r["before"])  # numbers only for implemented suggestions
            self._put("rule:a", "implemented")  # changed mind: the same record
            [r] = self._records()
            self.assertEqual(r["status"], "implemented")
            self.assertIsNotNone(r["before"])

            self._put("rule:a", "later")  # pending again: this round's record goes
            self.assertEqual(self._records(), [])
            self._put("rule:a", "implemented")
            self._put("rule:a", None)  # undo
            self.assertEqual(self._records(), [])

            # The decision expires (the suggestion may come back); deciding again starts a new record, the old stays
            self._put("rule:a", "implemented")
            SuggestionDecision.objects.filter(key="rule:a").update(updated_at=now_utc() - timedelta(days=suggestion_decisions.DONE_DAYS + 1))
            SuggestionRecord.objects.filter(key="rule:a").update(decided_at=now_utc() - timedelta(days=suggestion_decisions.DONE_DAYS + 1))
            self.client.get(f"/api/v1/suggestions/decisions?account_id={self.acc.id}")  # tidies
            self.assertEqual(len(self._records()), 1)  # the record outlives the decision
            self._put("rule:a", "implemented")
            self.assertEqual(len(self._records()), 2)

    def test_other_companies_cannot_see_or_judge(self):
        with as_owner():
            self._put("rule:a", "implemented")
        rec = SuggestionRecord.objects.get()
        other = Company.objects.create(name="Other", slug="other-co")
        with as_owner(other):
            self.assertEqual(self.client.get(f"/api/v1/suggestions/records?account_id={self.acc.id}").status_code, 404)
            self.assertEqual(self.client.put(f"/api/v1/suggestions/records/{rec.id}", {"verdict": "worked"}, format="json").status_code, 404)


class AutoTrackingTests(TestCase):
    """Suggestions move to Tracking by themselves: an idea a post was saved from, a suggestion followed by later posts,
    and one the data no longer shows (apps/recommendations/services/detect.py)."""

    def setUp(self):
        self.acc = make_account(name="Page", kind="company")
        self.client = APIClient()

    def _check(self, *keys):
        items = [{"key": k, "title": f"Title {k}", "area": "strategy"} for k in keys]
        return self.client.post("/api/v1/suggestions/check", {"account_id": self.acc.id, "items": items}, format="json")

    def _records(self):
        return self.client.get(f"/api/v1/suggestions/records?account_id={self.acc.id}").json()

    def test_saving_a_post_from_an_idea_moves_it_to_tracking(self):
        body = {"account_id": self.acc.id, "caption": "Draft", "goal": "brand", "topic": "Exam season", "suggestion_key": "ai:12:0"}
        with as_owner():
            self.assertEqual(self.client.post("/api/v1/planner", body, format="json").status_code, 201)
            [r] = self._records()
            self.assertEqual(
                (r["key"], r["title"], r["status"], r["area"], r["decided_by"]), ("ai:12:0", "Exam season", "implemented", "content", None)
            )
            self.assertIn("Create post", r["how"])
            self.assertEqual(SuggestionDecision.objects.get(key="ai:12:0").status, "implemented")
            # A bad key is refused rather than saved half-way
            self.assertEqual(self.client.post("/api/v1/planner", {**body, "suggestion_key": "x"}, format="json").status_code, 422)

    def test_a_suggestion_followed_by_later_posts_is_done(self):
        rules = {"suggestions": [{"id": "topic-more", "match": {"topic": "AI"}}]}
        with as_owner(), patch("apps.recommendations.services.detect.rules.build", return_value=rules):
            self.assertEqual(self._check("rule:topic-more").json(), {"moved": 0})  # first seen now
            Post.objects.create(account=self.acc, post_url="https://x/old", published_at=now_utc() - timedelta(days=3), topic="AI")
            self.assertEqual(self._check("rule:topic-more").json(), {"moved": 0})  # a post from before it appeared doesn't count
            Post.objects.create(account=self.acc, post_url="https://x/new", published_at=now_utc() + timedelta(seconds=1), topic="AI")
            self.assertEqual(self._check("rule:topic-more").json(), {"moved": 1})
            [r] = self._records()
            self.assertEqual((r["key"], r["status"]), ("rule:topic-more", "implemented"))
            self.assertEqual(r["how"], "1 post since has followed it")
            self.assertEqual(self._check("rule:topic-more").json(), {"moved": 0})  # decided: not again

    def test_a_suggestion_the_data_no_longer_shows_is_resolved(self):
        with as_owner():
            self._check("rule:lead:reply:4,9", "rule:page:tagline", "ai:3:0")
            self._check("rule:lead:reply:9", "rule:page:tagline", "ai:3:0")  # one lead answered: the same suggestion
            self.assertEqual(self._records(), [])
            self._put_not_for_us("rule:page:tagline")
            self.assertEqual(self._check().json(), {"moved": 1})  # all gone: the lead one resolved; AI ideas never are
            keys = {r["key"]: r for r in self._records()}
            self.assertEqual(set(keys), {"rule:lead:reply", "rule:page:tagline"})
            self.assertTrue(keys["rule:lead:reply"]["how"].startswith("No longer showing"))
            self.assertEqual(keys["rule:page:tagline"]["how"], "")  # decided by hand, left as it was
            self.assertFalse(SuggestionSeen.objects.exists())

    def _put_not_for_us(self, key):
        body = {"account_id": self.acc.id, "key": key, "status": "not_implemented", "title": "Tagline", "area": "brand"}
        self.client.put("/api/v1/suggestions/decisions", body, format="json")


class PageSetupDecisionTests(TestCase):
    def test_page_setup_stays_closed_but_post_this_week_comes_back(self):
        acc = make_account(name="Page", kind="company")
        old = now_utc() - timedelta(days=suggestion_decisions.DISMISSED_DAYS + 1)
        for key, status in (
            ("rule:page:tagline", "implemented"),
            ("rule:page:button", "not_implemented"),
            ("rule:page:active", "implemented"),
            ("rule:timing", "implemented"),
        ):
            SuggestionDecision.objects.create(account=acc, key=key, status=status)
        SuggestionDecision.objects.update(updated_at=old)
        suggestion_decisions.tidy(acc.id)
        self.assertEqual(set(SuggestionDecision.objects.values_list("key", flat=True)), {"rule:page:tagline", "rule:page:button"})
