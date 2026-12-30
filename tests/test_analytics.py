"""Analytics: classification, suggestions and decisions, similar posts, the posting-time model."""

import io
from datetime import date

from django.test import TestCase
from rest_framework.test import APIClient

from apps.analytics.services import performance as analytics
from apps.analytics.services import reports
from apps.ingestion.services.imports import linkedin_export
from core.models import Account, Company, Post, Snapshot
from tests.factories import EXPORTED, _post, as_owner, content_file, make_account


class AnalyticsWithImportedPostsTests(TestCase):
    def setUp(self):
        self.acc = make_account(name="AVAIBE", kind="company")
        posts = [
            _post(f"https://www.linkedin.com/feed/update/urn:li:activity:{i}", f"09/{i:02d}/2026", "Video", f"Post {i} about AI") for i in range(1, 8)
        ]
        linkedin_export.import_file(self.acc, "c.xls", content_file(posts), EXPORTED)

    def test_heatmap_excludes_date_only_posts_and_weekday_groups_include_them(self):
        posts = analytics.load_posts(self.acc.id)
        self.assertEqual(analytics.main_checkpoint(posts), "7d")
        hm = reports.heatmap(posts, "7d", "impressions", None)
        self.assertEqual(sum(c["posts"] for c in hm["cells"]), 0)
        self.assertEqual(hm["posts_without_time"], 7)
        days = reports.groups(posts, "7d", "weekday")
        self.assertEqual(sum(g["posts"] for g in days), 7)
        self.assertEqual(days[0]["key"], "Monday")  # in week order

    def test_every_summary_and_suggestion_runs_on_a_full_history(self):
        """Every report, the rule-based suggestions and Claude's context over varied posts (times, formats, topics,
        clicks), so a broken helper anywhere in them fails here rather than on the live site."""
        from datetime import datetime, timedelta, timezone

        from apps.ai.services import ideas
        from apps.recommendations.services import rules as suggestions

        start = datetime(2026, 6, 1, 6, tzinfo=timezone.utc)
        for i in range(36):
            p = Post.objects.create(
                account=self.acc,
                published_at=start + timedelta(days=i * 3, hours=i % 5),
                time_known=True,
                format=["text", "image", "carousel", "video"][i % 4],
                topic=["ERP", "LMS", "AI"][i % 3],
                hashtags=["#uae"],
                caption=f"Post {i}",
            )
            Snapshot.objects.create(
                post=p,
                checkpoint="7d",
                captured_at=p.published_at + timedelta(days=7),
                impressions=200 + 37 * i,
                clicks=3 + i % 7,
                reactions=10 + i % 9,
                comments=i % 4,
                reposts=i % 2,
            )
        posts = analytics.load_posts(self.acc.id)
        cp = analytics.main_checkpoint(posts)
        reports.overview(posts, cp)
        reports.rankings(posts, cp, "impressions", 5)
        reports.format_comparison(posts, cp)
        reports.heatmap(posts, cp, "impressions", None)
        reports.best_slots(posts, cp)
        reports.consistency(posts, cp)
        reports.due_snapshots(posts)
        reports.classifications(posts, cp, "impressions")
        for by in ("topic", "weekday", "format", "hashtag"):
            self.assertTrue(reports.groups(posts, cp, by))
        self.assertTrue(suggestions.build(posts)["suggestions"])
        self.assertTrue(ideas.build_context(self.acc))

    def test_api_import_and_edit_confirms_topic(self):
        client = APIClient()
        with as_owner():
            data = content_file([_post("https://www.linkedin.com/feed/update/urn:li:activity:77", "08/20/2026", "", "Your school LMS")])
            f = io.BytesIO(data)
            f.name = "avaibe_content_1794812594179.xls"
            res = client.post(
                f"/api/v1/import/linkedin-export?account_id={self.acc.id}", {"files": [f], "exported_on": "2026-11-16"}, format="multipart"
            )
            self.assertEqual(res.status_code, 200, res.content)
            self.assertEqual(res.json()["files"][0]["posts_created"], 1)

            p = Post.objects.get(linkedin_post_id="77")
            body = {
                "account_id": self.acc.id,
                "published_at": "2026-08-20T12:00:00",
                "format": "image",
                "topic": "Education & LMS",
                "post_url": p.post_url,
                "keywords": [],
                "hashtags": [],
            }
            res = client.put(f"/api/v1/posts/{p.id}", body, format="json")
            self.assertEqual(res.status_code, 200, res.content)
            p.refresh_from_db()
            self.assertFalse(p.topic_suggested)
            self.assertFalse(p.time_known)  # the edit form doesn't send it, so it stays date-only
            self.assertEqual(p.format, "image")

    def test_linkedin_export_saved_as_csv_gets_a_clear_message(self):
        client = APIClient()
        with as_owner():
            f = io.BytesIO(b"Date,Total followers,Organic followers" + bytes([10]) + b"11/01/2026,5,5" + bytes([10]))
            f.name = "followers.csv"
            res = client.post(f"/api/v1/import/csv?account_id={self.acc.id}", {"file": f}, format="multipart")
            self.assertEqual(res.status_code, 400, res.content)
            self.assertIn("original Excel file", res.content.decode())

    def test_profiles_are_hidden(self):
        """Founder and personal profiles are not part of the app for now: kept in the database, never shown."""
        founder = make_account(name="Founder", kind="founder", parent=self.acc)
        client = APIClient()
        with as_owner():
            ids = [a["id"] for a in client.get("/api/v1/accounts").json()]
            self.assertIn(self.acc.id, ids)
            self.assertNotIn(founder.id, ids)
            self.assertEqual(client.get(f"/api/v1/analytics/overview?account_id={founder.id}").status_code, 404)
        self.assertTrue(Account.objects.filter(id=founder.id).exists())  # not deleted


class SuggestionDecisionTests(TestCase):
    """Do it / Later / Dismiss are shared by the team, and "Later" comes back after a week."""

    def setUp(self):
        self.acc = make_account(name="AVAIBE", kind="company")
        self.client = APIClient()

    def _put(self, key, status):
        return self.client.put("/api/v1/suggestions/decisions", {"account_id": self.acc.id, "key": key, "status": status}, format="json")

    def test_decide_undo_and_later_expires(self):
        from datetime import timedelta

        from common.timeutil import now_utc
        from core.models import AIRun, SuggestionDecision

        run = AIRun.objects.create(account=self.acc, kind="ideas", model="m")  # decisions on Claude ideas need their run
        idea = f"ai:{run.id}:2"
        with as_owner():
            self.assertEqual(self._put("rule:tag-imported", "doing").status_code, 422)  # no "In progress" any more
            self.assertEqual(self._put("rule:tag-imported", "later").status_code, 200)
            self.assertEqual(self._put("rule:tag-imported", "implemented").json()["status"], "implemented")  # same row updated
            self.assertEqual(SuggestionDecision.objects.count(), 1)
            self.assertEqual(self._put(idea, "later").status_code, 200)
            keys = {d["key"] for d in self.client.get(f"/api/v1/suggestions/decisions?account_id={self.acc.id}").json()}
            self.assertEqual(keys, {"rule:tag-imported", idea})

            SuggestionDecision.objects.filter(key=idea).update(until=now_utc() - timedelta(minutes=1))
            keys = {d["key"] for d in self.client.get(f"/api/v1/suggestions/decisions?account_id={self.acc.id}").json()}
            self.assertEqual(keys, {"rule:tag-imported"})  # the week is up: back in the list

            self.assertEqual(self._put("rule:tag-imported", None).status_code, 200)  # undo
            self.assertFalse(SuggestionDecision.objects.filter(key="rule:tag-imported").exists())

            # Page set-up and lead suggestions (built in the app) carry a second ":" in their ids
            for key in ("rule:page:tagline", "rule:page:logo_banner", "rule:lead:start", "rule:lead:reply:1x9k2", "rule:lead:topic:3abq0:5"):
                self.assertEqual(self._put(key, "implemented").status_code, 200, key)
            self.assertEqual(self._put("bad key!", "implemented").status_code, 422)
            self.assertEqual(self._put("rule:lead:topic:School ERP:5", "implemented").status_code, 422)  # spaces: refused
            self.assertEqual(self._put("rule:x", "maybe").status_code, 422)


class SimilarPostsTests(TestCase):
    """Ideas are compared with past posts on the same topic, most-alike first, against the account's typical post
    (only once 3 posts with numbers exist)."""

    def test_same_topic_and_verdict(self):
        from datetime import datetime, timedelta, timezone

        avaibe = Company.objects.get(slug="avaibe")  # its topics (migration 0042) sort the posts and the ideas
        acc = make_account(company=avaibe, name="AVAIBE", kind="company")
        base = datetime(2026, 9, 1, 8, tzinfo=timezone.utc)
        rows = [
            ("AVAIBE Tech Debate", "Tech Debate: Team A vs Team B on AI coding tools", 400),
            ("AVAIBE Tech Debate", "Our latest debate brought two teams together", 300),
            ("AVAIBE Tech Debate", "Recap of the night: thanks to everyone who joined us, the speakers and the hosts", 350),
            ("Education & LMS", "Is your school LMS slowing teachers down?", 60),
            ("Education & LMS", "How UAE schools choose an LMS", 80),
            ("Education & LMS", "Three LMS questions to ask", 70),
            ("ERP & CRM", "ERP for UAE trading firms", 150),
            ("ERP & CRM", "Closing the books faster", 160),
        ]
        for i, (topic, cap, imp) in enumerate(rows):
            p = Post.objects.create(account=acc, published_at=base + timedelta(days=i), format="image", topic=topic, caption=cap)
            Snapshot.objects.create(post=p, checkpoint="24h", impressions=imp, captured_at=p.published_at + timedelta(hours=24))
        client = APIClient()
        q = [
            {"key": "debate", "text": "Turn the Tech Debate into a UAE business debate between two teams"},
            {"key": "school", "text": "School leaders series", "topic": "Education & LMS"},
            {"key": "none", "text": "Ask founders to share posts"},
            {"key": "erp", "text": "ERP series", "topic": "ERP & CRM"},
        ]
        with as_owner(avaibe):
            r = client.post("/api/v1/analytics/similar-posts", {"account_id": acc.id, "queries": q}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        res = r.json()["results"]
        self.assertEqual((res["debate"]["topic"], res["debate"]["count"], res["debate"]["verdict"]), ("AVAIBE Tech Debate", 3, "above"))
        self.assertEqual(res["debate"]["posts"][0]["impressions"], 400)  # "Team A vs Team B" shares more words
        self.assertEqual((res["school"]["count"], res["school"]["verdict"]), (3, "below"))
        self.assertEqual((res["erp"]["count"], res["erp"]["verdict"]), (2, None))  # too few posts to call it


class TimingModelTests(TestCase):
    """The posting-time model finds effects that are really there, and doesn't invent ones that aren't."""

    @staticmethod
    def _posts(plant: bool, seed: int = 7):
        import math
        import random
        from datetime import timedelta

        from apps.analytics.services.timing import Obs, day_labels
        from common.timeutil import work_slot_labels

        rng = random.Random(seed)
        topics_ = {"erp": 0.3, "ai": 0.0, "lms": -0.2, "cyber": 0.1}
        fmts = {"video": 0.4, "image": -0.2, "newsletter": 0.1}
        obs, d = [], date(2025, 11, 20)
        while d <= date(2026, 11, 15):
            if d.weekday() < 5:
                for _ in range(rng.choice([1, 1, 2])):
                    slot, fmt, topic = rng.choice(work_slot_labels()), rng.choice(list(fmts)), rng.choice(list(topics_))
                    labels = day_labels(d)
                    y = math.log(150) + 0.25 * (d - date(2025, 11, 20)).days / 360 + fmts[fmt] + topics_[topic]
                    if plant:
                        y += (0.35 if d.weekday() == 1 else 0) + (0.3 if slot == "4-6 PM" else 0) + (-0.45 if "ramadan" in labels else 0)
                    y += rng.gauss(0, 0.35)
                    obs.append(Obs(d, d.strftime("%A"), slot, fmt, topic, y, labels))
            d += timedelta(days=1)
        return obs

    def test_finds_planted_effects(self):
        from apps.analytics.services.timing import _effect, fit

        obs = self._posts(plant=True)
        m = fit(obs)
        self.assertEqual(_effect(m, "Tuesday", m.day["Tuesday"], m.n_day["Tuesday"])["verdict"], "better")
        self.assertEqual(_effect(m, "4-6 PM", m.slot["4-6 PM"], m.n_slot["4-6 PM"])["verdict"], "better")
        self.assertEqual(_effect(m, "ramadan", m.special["ramadan"], m.n_special["ramadan"])["verdict"], "worse")
        # The video format effect is credited to the format, not to timing
        self.assertGreater(m.fmt["video"], m.fmt["image"] + 0.4)

    def test_no_false_best_time(self):
        from apps.analytics.services.timing import _effect, fit

        obs = self._posts(plant=False)
        m = fit(obs)
        verdicts = [_effect(m, k, m.day[k], m.n_day[k])["verdict"] for k in m.day] + [
            _effect(m, k, m.slot[k], m.n_slot[k])["verdict"] for k in m.slot
        ]
        self.assertFalse({"better", "worse"} & set(verdicts), verdicts)

    def test_backtest_rates(self):
        """Over 10 datasets: the self-test usually confirms real timing effects and rarely 'confirms' noise."""
        from apps.analytics.services.timing import backtest

        helps_real = sum(backtest(self._posts(True, s))["verdict"] == "helps" for s in range(1, 11))
        helps_noise = sum(backtest(self._posts(False, s))["verdict"] == "helps" for s in range(1, 11))
        self.assertGreaterEqual(helps_real, 7)
        self.assertLessEqual(helps_noise, 1)


class DecisionTidyTests(TestCase):
    """Decisions don't pile up: old Done / Dismissed, expired Later and decisions on replaced Claude runs are removed."""

    def test_tidy(self):
        from datetime import timedelta

        from apps.recommendations.services import decisions as suggestion_decisions
        from common.timeutil import now_utc
        from core.models import AIRun, SuggestionDecision

        acc = make_account(name="AVAIBE", kind="company")
        old_run = AIRun.objects.create(account=acc, kind="ideas", model="m")
        new_run = AIRun.objects.create(account=acc, kind="ideas", model="m")
        now = now_utc()
        keep = [
            SuggestionDecision.objects.create(account=acc, key="rule:a", status="implemented"),
            SuggestionDecision.objects.create(account=acc, key="rule:b", status="not_implemented"),
            SuggestionDecision.objects.create(account=acc, key="rule:c", status="later", until=now + timedelta(days=3)),
            SuggestionDecision.objects.create(account=acc, key=f"ai:{new_run.id}:0", status="implemented"),
        ]
        gone = [
            SuggestionDecision.objects.create(account=acc, key="rule:d", status="later", until=now - timedelta(days=1)),
            SuggestionDecision.objects.create(account=acc, key="rule:e", status="implemented"),
            SuggestionDecision.objects.create(account=acc, key=f"ai:{old_run.id}:0", status="not_implemented"),
        ]
        SuggestionDecision.objects.filter(id=gone[1].id).update(updated_at=now - timedelta(days=suggestion_decisions.DONE_DAYS + 1))
        self.assertEqual(suggestion_decisions.tidy(acc.id), 3)
        self.assertEqual(set(SuggestionDecision.objects.values_list("id", flat=True)), {d.id for d in keep})


class SuggestionEvidenceTests(TestCase):
    """Suggestions rest on the page's own numbers: enough posts before a pattern is named, and the numbers shown."""

    def setUp(self):
        self.acc = make_account(name="Page", kind="company")

    def _add(self, days_ago: int, fmt: str, impressions: int):
        from datetime import timedelta

        from common.timeutil import now_utc

        p = Post.objects.create(account=self.acc, published_at=now_utc() - timedelta(days=days_ago), format=fmt, caption="Post")
        Snapshot.objects.create(post=p, checkpoint="7d", captured_at=p.published_at + timedelta(days=7), impressions=impressions)

    def _ids(self):
        from apps.recommendations.services import rules as suggestions

        return {s["id"]: s for s in suggestions.build(analytics.load_posts(self.acc.id))["suggestions"]}

    def _levers(self):
        from apps.recommendations.services import rules as suggestions

        return suggestions.build(analytics.load_posts(self.acc.id))["levers"]

    def test_next_slot_start_is_ahead(self):
        from datetime import datetime

        from common.timeutil import next_slot_start, now_utc

        at = datetime.fromisoformat(next_slot_start("Friday", "2-4 PM"))
        self.assertEqual((at.strftime("%A"), at.hour), ("Friday", 14))
        self.assertGreater(at, now_utc())
        self.assertIsNone(next_slot_start("Friday", "No such slot"))
        skipped = datetime.fromisoformat(next_slot_start("Friday", "2-4 PM", skip=lambda d: d == at.date()))
        self.assertEqual((skipped - at).days, 7)  # a holiday on that Friday: the one after

    def test_no_format_winner_before_the_baseline(self):
        for i in range(3):
            self._add(40 + i, "image", 1000)
            self._add(50 + i, "text", 200)
        self.assertIsNone(self._levers()["format"])  # 6 posts: under the 8-post baseline

        for i in range(6):
            self._add(60 + i, "text", 200)
        self.assertEqual(self._levers()["format"]["format"], "image")
        self.assertNotIn("format", self._ids())  # a lever for Content's post ideas, not a card of its own

    def test_high_confidence_needs_ten_posts(self):
        from apps.recommendations.services.rules import _confidence

        self.assertEqual(_confidence(9)["level"], "medium")
        self.assertEqual(_confidence(10)["level"], "high")

    def test_drop_in_reach_shows_its_numbers(self):
        for i in range(4):
            self._add(36 + i * 4, "text", 1000)
            self._add(8 + i * 4, "text", 400)
        self.assertNotIn("decline", self._ids())  # 4 posts a window: too few to call it a drop
        self._add(52, "text", 1000)
        self._add(24, "text", 400)
        why = " ".join(self._ids()["decline"]["why"])
        self.assertIn("median 400 impressions per post across 5 posts", why)
        self.assertIn("1,000 across 5 posts (-60%)", why)


class RisingTopicsTests(TestCase):
    """What the page's audience is warming to: a topic's median reach in the last 30 days against the 30 before."""

    def test_a_topic_whose_reach_climbs_is_rising(self):
        from datetime import timedelta

        from apps.analytics.services import reports
        from common.timeutil import now_utc

        acc = make_account(name="Page", kind="company")

        def add(days_ago, topic, impressions):
            p = Post.objects.create(account=acc, published_at=now_utc() - timedelta(days=days_ago), format="text", caption="Post", topic=topic)
            Snapshot.objects.create(post=p, checkpoint="7d", captured_at=p.published_at + timedelta(days=7), impressions=impressions)

        for d in (10, 20):
            add(d, "AI", 300)
            add(d, "Fees", 100)
        for d in (40, 50):
            add(d, "AI", 150)
            add(d, "Fees", 100)
        add(12, "Events", 900)  # one post: too few to call it rising
        add(45, "Events", 100)
        rising = reports.rising_topics(analytics.load_posts(acc.id), "7d")
        self.assertEqual(rising, [{"topic": "AI", "posts": 2, "median_impressions": 300, "before": 150, "change": "+100%"}])
