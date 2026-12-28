"""The market profile (apps/workspace/services/market.py): what a company saved wins, empty values come from the presets of its
target countries or its own country, and the Owner sets it in Settings -> Market or, optionally, when adding the
company."""

from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from apps.workspace.services import market, settings_store
from core.models import Company, User
from tests.factories import sign_in


class MarketProfileTests(TestCase):
    def setUp(self):
        settings_store.invalidate()
        self.addCleanup(settings_store.invalidate)
        self.co = Company.objects.create(name="Riyadh Clinics", slug="riyadh-clinics", country="SA")
        self.owner = User.objects.create_user("owner@clinics.test", company=self.co)
        self.admin = User.objects.create_user("admin@clinics.test", company=self.co)
        Company.objects.filter(id=self.co.id).update(super_admin=self.owner)

    def test_nothing_saved_follows_the_companys_own_country(self):
        p = market.profile(self.co.id)
        self.assertEqual(p["target_countries"], ["SA"])
        self.assertEqual((p["time_zone"], p["currency"], p["work_days"]), ("Asia/Riyadh", "SAR", [6, 0, 1, 2, 3]))
        self.assertIn("riyadh", p["target_cities"])
        self.assertEqual((p["target_industries"], p["industry_keywords"]), ([], []))
        self.assertEqual(p["posting_hours"], {"start": 8, "end": 20})

    def test_saved_values_win_and_the_first_target_country_sets_the_rest(self):
        settings_store.save("market", {"target_countries": ["ae", "QA"], "target_industries": ["education"]}, self.co.id)
        p = market.profile(self.co.id)
        self.assertEqual(p["target_countries"], ["AE", "QA"])
        self.assertEqual(p["target_country_names"], ["United Arab Emirates", "Qatar"])
        self.assertEqual((p["time_zone"], p["currency"]), ("Asia/Dubai", "AED"))
        self.assertTrue({"dubai", "doha"} <= set(p["target_cities"]))
        self.assertEqual(p["target_industry_labels"], ["Education"])
        self.assertIn("school", p["industry_keywords"])

        settings_store.save(
            "market",
            {
                "target_countries": ["AE"],
                "time_zone": "Europe/London",
                "currency": "usd",
                "work_days": [4, 0, 0],
                "posting_start": 7,
                "posting_end": 19,
                "target_cities": ["Dubai"],
            },
            self.co.id,
        )
        p = market.profile(self.co.id)
        self.assertEqual((p["time_zone"], p["currency"], p["work_days"]), ("Europe/London", "USD", [0, 4]))
        self.assertEqual((p["posting_hours"], p["target_cities"]), ({"start": 7, "end": 19}, ["dubai"]))

    def test_a_country_without_a_preset_falls_back(self):
        Company.objects.filter(id=self.co.id).update(country="IS")
        p = market.profile(self.co.id)
        self.assertEqual((p["target_countries"], p["time_zone"], p["currency"], p["target_cities"]), (["IS"], "UTC", "USD", []))

    def test_settings_screen_saves_and_checks_the_profile(self):
        c = sign_in(APIClient(), self.owner)
        body = c.get("/api/v1/settings").json()
        self.assertEqual(body["market"]["time_zone"], "Asia/Riyadh")

        for bad, words in [
            ({"target_countries": ["XX"]}, "Unknown country"),
            ({"target_industries": ["mining"]}, "Unknown industry"),
            ({"time_zone": "Mars/Base"}, "Unknown time zone"),
            ({"currency": "ZZZ"}, "Unknown currency"),
            ({"work_days": [7]}, "Work days"),
            ({"posting_start": 9}, "Set both"),
            ({"posting_start": 18, "posting_end": 9}, "must be after"),
        ]:
            res = c.put("/api/v1/settings/market", bad, format="json")
            self.assertEqual(res.status_code, 400, bad)
            self.assertIn(words, res.json()["detail"], bad)

        self.assertEqual(c.put("/api/v1/settings/market", {"target_countries": ["AE"]}, format="json").status_code, 200)
        self.assertEqual(c.get("/api/v1/settings").json()["market"]["time_zone"], "Asia/Dubai")
        c.post("/api/v1/settings/market/reset")
        self.assertEqual(c.get("/api/v1/settings").json()["market"]["time_zone"], "Asia/Riyadh")

        admin = sign_in(APIClient(), self.admin)
        self.assertEqual(admin.put("/api/v1/settings/market", {"target_countries": ["AE"]}, format="json").status_code, 403)


class MarketAtSignUpTests(TestCase):
    def setUp(self):
        settings_store.invalidate()
        self.addCleanup(settings_store.invalidate)
        self.user = User.objects.create_user("new@school.test")
        self.c = sign_in(APIClient(), self.user)

    def test_targets_are_optional_when_adding_the_company(self):
        r = self.c.post("/api/v1/company", {"name": "Plain Co", "linkedin_url": "plain-co", "country": "GB"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(market.profile(Company.objects.get(name="Plain Co").id)["target_countries"], ["GB"])

    def test_targets_given_start_the_profile(self):
        bad = self.c.post("/api/v1/company", {"name": "Gulf Schools", "linkedin_url": "gulf-schools", "target_countries": ["XX"]}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertFalse(Company.objects.filter(name="Gulf Schools").exists())  # nothing half-made

        r = self.c.post(
            "/api/v1/company",
            {
                "name": "Gulf Schools",
                "linkedin_url": "gulf-schools",
                "country": "AE",
                "target_countries": ["AE", "OM"],
                "target_industries": ["education"],
            },
            format="json",
        )
        self.assertEqual(r.status_code, 201)
        p = market.profile(Company.objects.get(name="Gulf Schools").id)
        self.assertEqual((p["target_countries"], p["target_industries"]), (["AE", "OM"], ["education"]))


class LocalTimeTests(TestCase):
    """Times shown, posting slots and dates typed without a zone follow the company's market profile."""

    def setUp(self):
        settings_store.invalidate()
        self.addCleanup(settings_store.invalidate)
        self.addCleanup(market.use_company, None)

    def test_slots_follow_the_posting_hours(self):
        from common.timeutil import slot_labels, use_local

        use_local("UTC")
        self.assertEqual(slot_labels(), ["8-10 AM", "10 AM-12 PM", "12-2 PM", "2-4 PM", "4-6 PM", "6-8 PM", "Outside 8 AM-8 PM"])
        use_local("UTC", 9, 14)
        self.assertEqual(slot_labels(), ["9-11 AM", "11 AM-1 PM", "1-2 PM", "Outside 9 AM-2 PM"])

    def test_a_post_is_shown_in_each_companys_own_time(self):
        from datetime import datetime, timezone

        from apps.analytics.services.metrics import post_summary
        from common.serializer_fields import LocalDateTimeField
        from core.models import Account, Post

        riyadh = Company.objects.create(name="Riyadh Co", slug="riyadh-co", country="SA")
        dubai = Company.objects.create(name="Dubai Co", slug="dubai-co", country="AE")
        acc = Account.objects.create(name="Page", kind="company", company=riyadh)
        post = Post.objects.create(account=acc, published_at=datetime(2026, 12, 1, 6, 30, tzinfo=timezone.utc), format="text")

        market.use_company(riyadh.id)
        s = post_summary(post)
        self.assertEqual((s["published_at_local"], s["slot_local"]), ("2026-12-01 09:30", "8-10 AM"))
        # A time typed without a zone is the company's local time
        self.assertEqual(LocalDateTimeField().run_validation("2026-12-01 09:30"), datetime(2026, 12, 1, 6, 30, tzinfo=timezone.utc))

        market.use_company(dubai.id)
        s = post_summary(post)
        self.assertEqual((s["published_at_local"], s["slot_local"]), ("2026-12-01 10:30", "10 AM-12 PM"))

        settings_store.save("market", {"posting_start": 9, "posting_end": 17}, dubai.id)
        market.use_company(dubai.id)
        self.assertEqual(post_summary(post)["slot_local"], "9-11 AM")

    def test_the_signed_in_details_carry_the_profile(self):
        co = Company.objects.create(name="Doha Co", slug="doha-co", country="QA")
        user = User.objects.create_user("me@doha.test", company=co)
        me = sign_in(APIClient(), user).get("/api/v1/auth/me").json()
        self.assertEqual((me["market"]["time_zone"], me["market"]["currency"]), ("Asia/Qatar", "QAR"))
        loner = User.objects.create_user("solo@nowhere.test")
        self.assertIsNone(sign_in(APIClient(), loner).get("/api/v1/auth/me").json()["market"])


class TargetShareTests(TestCase):
    """The target-market and industry shares of an audience follow the company's market profile."""

    def setUp(self):
        settings_store.invalidate()
        self.addCleanup(settings_store.invalidate)
        self.addCleanup(market.use_company, None)

    def test_shares_follow_the_market(self):
        from apps.analytics.services.segments import all_shares

        rows = [
            ("location", "Riyadh, Saudi Arabia", 0.2),
            ("location", "Jeddah, Saudi Arabia", 0.1),
            ("location", "Dubai, United Arab Emirates", 0.3),
            ("industry", "Hospitals and Health Care", 0.25),
            ("industry", "Primary and Secondary Education", 0.15),
        ]
        co = Company.objects.create(name="Riyadh Clinics", slug="riyadh-clinics-2", country="SA")
        market.use_company(co.id)
        s = all_shares(rows)
        self.assertAlmostEqual(s["target_share"], 0.3)
        self.assertIsNone(s["industry_share"])  # every industry is the target: no industry share

        settings_store.save("market", {"target_countries": ["AE"], "target_industries": ["education"]}, co.id)
        market.use_company(co.id)
        s = all_shares(rows)
        self.assertAlmostEqual(s["target_share"], 0.3)
        self.assertAlmostEqual(s["industry_share"], 0.15)

        settings_store.save("market", {"target_countries": ["SA", "AE"], "target_industries": ["healthcare"]}, co.id)
        market.use_company(co.id)
        s = all_shares(rows)
        self.assertAlmostEqual(s["target_share"], 0.6)
        self.assertAlmostEqual(s["industry_share"], 0.25)


class PromptTests(TestCase):
    """Claude's prompts and web search name the signed-in company and its market, never a fixed one."""

    def setUp(self):
        settings_store.invalidate()
        self.addCleanup(settings_store.invalidate)
        self.addCleanup(market.use_company, None)

    def test_prompts_and_search_follow_the_company(self):
        from apps.ai.services import chat, compare, ideas, post_assist, research, trends
        from apps.ai.services.context import fill, search_location

        co = Company.objects.create(name="Riyadh Clinics", slug="riyadh-clinics-3", country="SA")
        settings_store.save("market", {"target_industries": ["healthcare"]}, co.id)
        settings_store.save("brand", {"company_summary": "Private clinics"}, co.id)
        market.use_company(co.id)

        for prompt in (
            chat.POST_CHAT_SYSTEM,
            compare.COMPARE_SYSTEM,
            ideas.SYSTEM,
            post_assist.POST_SYSTEM,
            post_assist.POST_SYSTEM + post_assist.MEDIA_RULES,
            research.RESEARCH_SYSTEM,
            trends.RESEARCH_SYSTEM,
            trends.IDEAS_SYSTEM,
        ):
            text = fill(prompt)
            self.assertIn("Riyadh Clinics", text)
            self.assertNotRegex(text, r"\{(company|place|audience|zone|weekend|offer)\}")
            for word in ("AVAIBE", "UAE", "Dubai"):
                self.assertNotIn(word, text)
        self.assertIn("healthcare decision-makers in Saudi Arabia", fill(compare.COMPARE_SYSTEM))
        self.assertIn("Asia/Riyadh time; the weekend is Friday and Saturday", fill(compare.COMPARE_SYSTEM))
        self.assertIn("(Private clinics)", fill(ideas.SYSTEM))
        self.assertEqual(search_location(), {"type": "approximate", "timezone": "Asia/Riyadh", "country": "SA", "city": "Riyadh"})


class SeveralCountriesTests(TestCase):
    """Two or more target countries: each is counted on its own, whether LinkedIn lists it whole or by its cities."""

    def setUp(self):
        settings_store.invalidate()
        self.addCleanup(settings_store.invalidate)
        self.addCleanup(market.use_company, None)
        self.co = Company.objects.create(name="Gulf Co", slug="gulf-co", country="AE")

    def share(self, rows, **saved):
        from apps.analytics.services.segments import target_share

        settings_store.save("market", {"target_countries": ["AE", "SA"], **saved}, self.co.id)
        market.use_company(self.co.id)
        return target_share([("location", v, s) for v, s in rows])

    def test_one_country_whole_the_other_by_cities(self):
        rows = [
            ("United Arab Emirates", 0.30),  # the whole country: its cities below are already inside it
            ("Dubai, United Arab Emirates", 0.20),
            ("Riyadh, Saudi Arabia", 0.10),
            ("Jeddah", 0.05),  # a known Saudi city listed without its country
            ("India", 0.25),
        ]
        self.assertAlmostEqual(self.share(rows), 0.45)

    def test_both_by_cities_and_nothing_counted_twice(self):
        rows = [("Dubai, United Arab Emirates", 0.20), ("Abu Dhabi", 0.05), ("Riyadh, Saudi Arabia", 0.10), ("Mumbai, India", 0.30)]
        self.assertAlmostEqual(self.share(rows), 0.35)

    def test_extra_cities_count_once(self):
        rows = [("Saudi Arabia", 0.10), ("Al Khobar Area", 0.04), ("Fujairah Region", 0.02)]
        # Khobar is inside Saudi Arabia (counted whole); the typed-in "fujairah region" adds once
        self.assertAlmostEqual(self.share(rows, target_cities=["al khobar area", "fujairah region"]), 0.12)

    def test_places_match_as_whole_words(self):
        """'Oman' must not count Romania, nor 'India' Indiana."""
        settings_store.save("market", {"target_countries": ["OM", "IN"]}, self.co.id)
        market.use_company(self.co.id)
        from apps.analytics.services.segments import target_share

        rows = [("Bucharest, Romania", 0.30), ("Indianapolis, Indiana, United States", 0.10), ("Muscat, Oman", 0.05), ("Pune, India", 0.02)]
        self.assertAlmostEqual(target_share([("location", v, s) for v, s in rows]), 0.07)

    def test_other_names_linkedin_uses_count(self):
        """TÃ¼rkiye may appear as Turkey; Hong Kong SAR as Hong Kong."""
        from apps.analytics.services.segments import target_share

        settings_store.save("market", {"target_countries": ["TR", "HK"]}, self.co.id)
        market.use_company(self.co.id)
        self.assertAlmostEqual(target_share([("location", "Istanbul, Turkey", 0.10), ("location", "Hong Kong", 0.05)]), 0.15)
        self.assertAlmostEqual(target_share([("country", "Turkey", 0.10), ("country", "Hong Kong SAR", 0.04), ("country", "India", 0.5)]), 0.14)

    def test_exact_country_counts_win(self):
        """With LinkedIn's per-country counts (API sync), the share is their sum; the top-places list is not added."""
        from apps.analytics.services.segments import target_share

        settings_store.save("market", {"target_countries": ["AE", "SA"]}, self.co.id)
        market.use_company(self.co.id)
        rows = [
            ("country", "United Arab Emirates", 0.30),
            ("country", "Saudi Arabia", 0.08),
            ("country", "India", 0.40),
            ("location", "Dubai, United Arab Emirates", 0.20),
            ("location", "Riyadh, Saudi Arabia", 0.05),
        ]
        self.assertAlmostEqual(target_share(rows), 0.38)

    def test_profile_maps_cities_to_countries(self):
        settings_store.save("market", {"target_countries": ["AE", "SA"]}, self.co.id)
        cc = market.profile(self.co.id)["city_countries"]
        self.assertEqual((cc["dubai"], cc["riyadh"]), ("United Arab Emirates", "Saudi Arabia"))


class CalendarTests(TestCase):
    """The calendar shows each company the dates of its own market."""

    def setUp(self):
        settings_store.invalidate()
        self.addCleanup(settings_store.invalidate)
        self.addCleanup(market.use_company, None)
        self.co = Company.objects.create(name="Cal Co", slug="cal-co", country="SA")

    def items(self, **saved):
        from datetime import date

        from apps.workspace.services import calendar_data

        settings_store.save("market", saved, self.co.id)
        market.use_company(self.co.id)
        return calendar_data.items_between(date(2026, 1, 1), date(2026, 12, 31))

    def test_saudi_company_sees_saudi_dates_only(self):
        its = self.items()
        holidays = {(i["title"], i["country"]) for i in its if i["kind"] == "holiday"}
        self.assertIn(("National Day", "Saudi Arabia"), holidays)
        self.assertFalse(any(c == "United Arab Emirates" for _, c in holidays))
        self.assertFalse(any(i["title"] == "GITEX Global" for i in its))  # a Dubai event
        ramadan = next(i for i in its if i["title"] == "Ramadan")
        self.assertEqual((ramadan["country"], ramadan["tag"]), ("", "ramadan"))

    def test_two_countries_and_an_extra_holiday_country(self):
        its = self.items(target_countries=["AE", "SA"], holiday_countries=["IN"])
        kinds = {(i["kind"], i["country"]) for i in its if "holiday" in i["kind"]}
        self.assertEqual(kinds, {("holiday", "United Arab Emirates"), ("holiday", "Saudi Arabia"), ("other_holiday", "India")})
        self.assertTrue(any(i["tag"] == "summer" for i in its))

    def test_every_offered_country_has_its_holidays(self):
        from apps.content.services.calendar import holidays_missing
        from apps.workspace.services import calendar_data
        from common.constants.markets import COUNTRIES

        self.assertEqual([c for c in COUNTRIES if not calendar_data.public_holidays(c)], [])
        its = self.items(target_countries=["QA"])
        self.assertIn(("Qatar National Day", "Qatar"), {(i["title"], i["country"]) for i in its if i["kind"] == "holiday"})
        self.assertEqual(holidays_missing(), [])

    def test_days_of_one_holiday_are_joined(self):
        from apps.workspace.services import calendar_data

        eid = next(r for r in calendar_data.public_holidays("SA") if r[2] == "Eid al-Fitr" and r[0].startswith("2026"))
        self.assertEqual((eid[0], eid[1]), ("2026-03-19", "2026-03-24"))  # four days plus the observed ones
        later = [r for r in calendar_data.public_holidays("AE") if r[0].startswith("2027-03")]
        self.assertEqual(later[0][5], "expected")  # Islamic holidays ahead are estimates

    def test_posting_time_model_uses_the_market(self):
        from datetime import date

        from apps.analytics.services.timing import day_labels

        self.items(target_countries=["SA"])
        self.assertIn("holiday", day_labels(date(2026, 9, 23)))  # Saudi National Day
        self.assertNotIn("holiday", day_labels(date(2026, 12, 2)))  # UAE National Day: not this market


class CountryListTests(SimpleTestCase):
    def test_frontend_and_server_list_the_same_countries(self):
        """src/lib/countries.ts (pickers, regions) and core/constants/markets.py (presets) must name the same countries,
        with the same names, currencies and other names."""
        import re
        from pathlib import Path

        from common.constants.markets import COUNTRIES

        ts = (Path(__file__).resolve().parents[3] / "frontend" / "src" / "lib" / "countries.ts")
        if not ts.exists():
            self.skipTest("the frontend repository isn't next to the server")
        front = {}
        for iso, name, cur, aka in re.findall(r"iso: '(\w\w)', name: '([^']+)', code: '\d+', currency: '(\w+)'(?:, aka: \[([^\]]*)\])?", ts.read_text(encoding="utf-8")):
            front[iso] = (name, cur, re.findall(r"'([^']+)'", aka))
        back = {iso: (c["name"], c["currency"], c.get("aka", [])) for iso, c in COUNTRIES.items()}
        self.assertEqual(front, back)
        from common.constants.markets import MAX_TARGET_COUNTRIES

        limit = re.search(r"MAX_TARGET_COUNTRIES = (\d+)", (ts.parent / "markets.ts").read_text(encoding="utf-8"))
        self.assertEqual(int(limit.group(1)), MAX_TARGET_COUNTRIES)
        regions = re.findall(r"codes: \[([^\]]*)\]", ts.read_text(encoding="utf-8"))
        self.assertTrue(regions)
        for codes in regions:
            self.assertEqual([c for c in re.findall(r"'(\w\w)'", codes) if c not in COUNTRIES], [])
