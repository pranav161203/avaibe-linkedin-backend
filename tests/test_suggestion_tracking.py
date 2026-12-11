"""Suggestion tracking: Implemented / Not implemented are recorded for good, with the page's numbers before and after
and the team's verdict."""

from datetime import timedelta

from django.test import TestCase
from rest_framework.test import APIClient

from apps.recommendations.services import decisions as suggestion_decisions
from common.timeutil import now_utc
from core.models import Company, PageDaily, Post, Snapshot, SuggestionDecision, SuggestionRecord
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
