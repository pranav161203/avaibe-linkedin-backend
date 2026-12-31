"""The News page (apps/news): reading each news source, merging them into one list, and each source's rules: live
sources kept in memory, stored sources saved in the database and asked again only when stale and within budget."""

import os
from datetime import timedelta
from unittest import mock

import httpx
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from apps.news import services as news
from apps.workspace.services import settings_store
from common.timeutil import now_utc
from core.models import NewsArticle, NewsFetch
from services.news import apitube, currents, gnews, newsdata, rss
from services.news.base import NewsSourceError, QuotaError, plain, to_iso
from tests.auth_base import AuthTestCase

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel><title>World news | The Daily Test</title>
<item><title>Schools adopt new &amp; better e-learning tools</title><link>https://example.com/a?utm_source=rss</link>
<pubDate>Tue, 15 Dec 2026 10:00:00 GMT</pubDate><description>&lt;p&gt;A &lt;b&gt;short&lt;/b&gt; summary.&lt;/p&gt;</description>
<media:content url="https://example.com/a.jpg" medium="image"/></item>
<item><title>Football final tonight</title><link>https://example.com/b</link><pubDate>Tue, 15 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>No link here</title></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Design Weekly - all posts</title>
<entry><title>UX patterns for 2027</title><link rel="alternate" href="https://design.example/ux"/>
<updated>2026-12-14T08:30:00Z</updated><summary>Patterns.</summary></entry></feed>"""


def _ago(days: float) -> str:
    """A publication time this many days back: merging drops stories older than NEWS_MAX_AGE_DAYS, so fixed dates expire."""
    return (now_utc() - timedelta(days=days)).isoformat()


def _article(title, url, published="default", provider="rss", summary="", image=None):
    published = _ago(16) if published == "default" else published
    return {"title": title, "url": url, "source": "Test", "published_at": published, "summary": summary, "image": image, "provider": provider}


def _http(routes: dict):
    """A stand-in for httpx.get: the first route whose text is in the address answers (bytes, a dict or a status)."""

    def get(url, params=None, timeout=None, follow_redirects=None, headers=None):
        for part, answer in routes.items():
            if part in url:
                request = httpx.Request("GET", url, params=params)
                if isinstance(answer, int):
                    return httpx.Response(answer, request=request)
                if isinstance(answer, bytes):
                    return httpx.Response(200, content=answer, request=request)
                return httpx.Response(200, json=answer, request=request)
        raise httpx.ConnectError("no route", request=httpx.Request("GET", url))

    return mock.patch("services.news.base.httpx.get", side_effect=get)


class ReadingSourcesTests(SimpleTestCase):
    def test_rss_items_become_clean_articles(self):
        with _http({"feed": RSS}):
            items = rss.fetch("https://example.com/feed", 5, 300)
        self.assertEqual(len(items), 2)  # the item without a link is skipped
        a = items[0]
        self.assertEqual(a["title"], "Schools adopt new & better e-learning tools")
        self.assertEqual((a["source"], a["summary"], a["image"]), ("The Daily Test", "A short summary.", "https://example.com/a.jpg"))
        self.assertEqual(a["published_at"], "2026-12-15T10:00:00+00:00")

    def test_atom_entries_are_read_too(self):
        with _http({"atom": ATOM}):
            (a,) = rss.fetch("https://design.example/atom", 5, 300)
        self.assertEqual((a["title"], a["url"], a["source"]), ("UX patterns for 2027", "https://design.example/ux", "Design Weekly"))
        self.assertEqual(a["published_at"], "2026-12-14T08:30:00+00:00")

    def test_a_page_that_is_not_a_feed_is_an_error(self):
        with _http({"feed": b"<html><body>Not here</body></html>"}), self.assertRaises(NewsSourceError):
            rss.fetch("https://example.com/feed", 5, 300)

    def test_dates_and_text_are_normalised(self):
        self.assertEqual(to_iso("2026-12-16 10:00:00 +0000"), "2026-12-16T10:00:00+00:00")
        self.assertEqual(to_iso("2026-12-16T14:00:00+04:00"), "2026-12-16T10:00:00+00:00")
        self.assertIsNone(to_iso("yesterday"))
        self.assertEqual(plain("One  two three four", 9), "One two…")

    def test_news_apis_send_the_key_in_a_header_never_in_the_address(self):
        seen = []

        def get(url, params=None, timeout=None, follow_redirects=None, headers=None):
            seen.append((params, headers))
            return httpx.Response(200, json={"status": "success", "results": []}, request=httpx.Request("GET", url))

        with mock.patch("services.news.base.httpx.get", side_effect=get):
            newsdata.search("secret-key", "ai", ["AE"], 5, 300)
        params, headers = seen[0]
        self.assertNotIn("secret-key", str(params))
        self.assertEqual(headers["X-ACCESS-KEY"], "secret-key")
        self.assertEqual(params["country"], "ae")

    def test_each_news_api_reply_becomes_articles(self):
        replies = {
            "newsdata.io": {
                "status": "success",
                "results": [{"title": "N", "link": "https://n.example/1", "source_name": "Paper", "pubDate": "2026-12-15 10:00:00"}],
            },
            "gnews.io": {
                "articles": [{"title": "G", "url": "https://g.example/1", "source": {"name": "Wire"}, "publishedAt": "2026-12-15T10:00:00Z"}]
            },
            "currentsapi": {"status": "ok", "news": [{"title": "C", "url": "https://www.c.example/1", "published": "2026-12-15 10:00:00 +0000"}]},
            "apitube.io": {"status": "ok", "results": [{"title": "A", "href": "https://a.example/1", "published_at": "2026-12-15T10:00:00.000Z"}]},
        }
        with _http(replies):
            got = [
                newsdata.search("k", "q", [], 5, 300)[0],
                gnews.search("k", "q", None, 5, 300)[0],
                currents.search("k", "q", None, 5, 300)[0],
                apitube.search("k", "q", [], 5, 300)[0],
            ]
        self.assertEqual([a["source"] for a in got], ["Paper", "Wire", "c.example", "a.example"])
        self.assertEqual({a["published_at"] for a in got}, {"2026-12-15T10:00:00+00:00"})

    def test_limit_reached_is_a_quota_error(self):
        with _http({"gnews.io": 429}), self.assertRaises(QuotaError):
            gnews.search("k", "q", None, 5, 300)
        with _http({"newsdata.io": {"status": "error", "results": {"code": "RateLimitExceeded"}}}), self.assertRaises(QuotaError):
            newsdata.search("k", "q", [], 5, 300)


class MergingTests(SimpleTestCase):
    def test_copies_of_a_story_are_shown_once_and_newest_comes_first(self):
        merged = news._merge(
            [
                _article("Old story", "https://x.example/old", _ago(29)),
                _article("Big launch today", "https://www.x.example/launch/?utm_source=a", provider="rss"),
                _article("Big launch today!", "https://other.example/copy", provider="newsdata", summary="More detail"),
                _article("Undated", "https://x.example/undated", None),
                _article("Newest", "https://x.example/new", _ago(1)),
            ]
        )
        self.assertEqual([a["title"] for a in merged][:3], ["Newest", "Big launch today!", "Old story"])
        self.assertEqual(merged[-1]["title"], "Undated")
        self.assertEqual(sum("launch" in a["title"].lower() for a in merged), 1)  # the copy with a summary wins

    def test_feed_articles_are_not_crowded_out_by_newer_api_results(self):
        older_feed = [_article(f"Feed {i}", f"https://f.example/{i}", _ago(20 - i)) for i in range(3)]
        newer_api = [_article(f"API {i}", f"https://a.example/{i}", _ago(10 - i), provider="gnews") for i in range(5)]
        with mock.patch("apps.news.services.NEWS_MAX_ARTICLES", 4), mock.patch("apps.news.services.NEWS_API_RESERVED", 1):
            merged = news._merge(newer_api + older_feed)
        self.assertEqual([a["title"] for a in merged], ["API 4", "Feed 2", "Feed 1", "Feed 0"])  # newest first still

    def test_noisy_api_stories_and_games_are_left_out(self):
        on_topic = _article("LinkedIn adds video ads for company pages", "https://a.example/1", provider="newsdata")
        mention = _article("LinkedIn is increasingly being used as a dating site", "https://a.example/2", provider="gnews")
        game = _article("LinkedIn Pinpoint today: answers", "https://a.example/3", provider="newsdata")
        feed = _article("How one firm grew on LinkedIn", "https://feed.example/4")
        self.assertEqual([a for a in (on_topic, mention, game, feed) if news._relevant(a, "linkedin")], [on_topic, feed])
        # Other topics keep every API story but games and horoscopes
        horoscope = _article("Aquarius horoscope today", "https://a.example/5", provider="gnews")
        self.assertEqual([a for a in (mention, horoscope) if news._relevant(a, "careers")], [mention])

    def test_api_searches_quote_anything_but_plain_words(self):
        self.assertEqual(
            news._api_query(["edtech", "e-learning", "learning management system", "AI", "fifth"]),
            'edtech OR "e-learning" OR "learning management system" OR AI',
        )


PROFILE = {"target_label": "United Arab Emirates", "target_countries": ["AE"], "industry_keywords": ["education"]}
KEYS = {"NEWSDATA_API_KEY": "nd", "GNEWS_API_KEY": "", "CURRENTS_API_KEY": "", "APITUBE_API_KEY": ""}


class SourceRulesTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        patcher = mock.patch.dict(os.environ, KEYS)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.newsdata = mock.patch(
            "apps.news.services.newsdata.search",
            return_value=[_article("Schools go digital", "https://n.example/1", provider="newsdata")],
        )
        self.feed = mock.patch("apps.news.services.rss.fetch", return_value=[_article("Feed item", "https://f.example/1")])
        self.nd = self.newsdata.start()
        self.rss = self.feed.start()
        self.addCleanup(self.newsdata.stop)
        self.addCleanup(self.feed.stop)

    def test_stored_sources_are_saved_and_not_asked_again_until_stale(self):
        out = news.latest("edtech", "world", PROFILE)
        self.assertEqual({a["provider"] for a in out["articles"]}, {"rss", "newsdata"})
        self.assertEqual(NewsArticle.objects.count(), 1)
        self.assertEqual(NewsFetch.objects.filter(provider="newsdata", ok=True).count(), 1)

        cache.clear()  # memory gone (a restart): the stored articles still show, without a new request
        again = news.latest("edtech", "world", PROFILE)
        self.assertEqual(self.nd.call_count, 1)
        self.assertIn("Schools go digital", [a["title"] for a in again["articles"]])

        NewsFetch.objects.update(fetched_at=now_utc() - timedelta(hours=7))  # older than NewsData's 6 hours
        news.latest("edtech", "world", PROFILE)
        self.assertEqual(self.nd.call_count, 2)

    def test_live_feeds_are_kept_in_memory(self):
        news.latest("software", "world", PROFILE)
        calls = self.rss.call_count
        news.latest("software", "world", PROFILE)
        self.assertEqual(self.rss.call_count, calls)

    def test_a_used_up_daily_budget_stops_requests_but_saved_news_still_shows(self):
        news.latest("ai", "world", PROFILE)
        now = now_utc()
        NewsFetch.objects.bulk_create([NewsFetch(provider="newsdata", feed_key="other", fetched_at=now, ok=True) for _ in range(180)])
        news.latest("edtech", "world", PROFILE)  # a new list, but no budget left today
        self.assertEqual(self.nd.call_count, 1)

    def test_the_window_budget_is_respected(self):
        now = now_utc()
        NewsFetch.objects.bulk_create([NewsFetch(provider="newsdata", feed_key="other", fetched_at=now, ok=True) for _ in range(25)])
        news.latest("edtech", "world", PROFILE)
        self.nd.assert_not_called()

    def test_a_source_that_reached_its_limit_rests(self):
        self.nd.side_effect = QuotaError("limit reached")
        out = news.latest("edtech", "world", PROFILE)
        status = next(s for s in out["sources"] if s["key"] == "newsdata")
        self.assertEqual((status["ok"], status["note"]), (False, "Limit reached"))
        self.assertEqual(out["articles"][0]["provider"], "rss")  # the feeds still show
        news.latest("ai", "world", PROFILE)  # another list, within NewsData's 15-minute rest
        self.assertEqual(self.nd.call_count, 1)

    def test_a_failed_request_is_tried_again_after_a_short_wait(self):
        self.nd.side_effect = NewsSourceError("HTTP 500")
        news.latest("edtech", "world", PROFILE)
        cache.clear()
        news.latest("edtech", "world", PROFILE)
        self.assertEqual(self.nd.call_count, 1)
        NewsFetch.objects.update(fetched_at=now_utc() - timedelta(minutes=31))
        news.latest("edtech", "world", PROFILE)
        self.assertEqual(self.nd.call_count, 2)

    def test_a_source_without_a_key_is_off(self):
        with mock.patch.dict(os.environ, {"NEWSDATA_API_KEY": ""}):
            out = news.latest("edtech", "world", PROFILE)
        self.nd.assert_not_called()
        self.assertEqual([s["key"] for s in out["sources"]], ["rss"])

    def test_market_news_asks_for_the_companys_countries(self):
        out = news.latest("edtech", "market", PROFILE)
        self.assertEqual(out["scope"], "market")
        self.assertEqual(self.nd.call_args.args[2], ["AE"])

    def test_market_feeds_keep_only_items_about_the_topic(self):
        self.rss.return_value = [
            _article("Schools adopt e-learning", "https://f.example/1"),
            _article("Football final tonight", "https://f.example/2"),
        ]
        titles = [a["title"] for a in news.latest("edtech", "market", PROFILE)["articles"]]
        self.assertIn("Schools adopt e-learning", titles)
        self.assertNotIn("Football final tonight", titles)

    def test_world_news_reads_only_feeds_worldwide(self):
        out = news.latest("world", "market", PROFILE)
        self.assertEqual(out["scope"], "world")
        self.nd.assert_not_called()

    def test_without_target_countries_there_is_no_market(self):
        profile = {**PROFILE, "target_countries": []}
        self.assertNotIn("market", [t["key"] for t in news.topics(profile)["topics"]])
        self.assertEqual(news.latest("edtech", "market", profile)["scope"], "world")

    def test_old_articles_and_requests_are_deleted(self):
        old = now_utc() - timedelta(days=40)
        NewsArticle.objects.create(
            feed_key="k", provider="newsdata", topic="ai", scope="world", url="https://o.example", title="Old", source="S", fetched_at=old
        )
        NewsFetch.objects.create(provider="newsdata", feed_key="k", fetched_at=old, ok=True)
        news.latest("edtech", "world", PROFILE)
        self.assertFalse(NewsArticle.objects.filter(title="Old").exists())
        self.assertFalse(NewsFetch.objects.filter(feed_key="k").exists())


class NewsEndpointTests(AuthTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        settings_store.invalidate()
        self.addCleanup(settings_store.invalidate)
        settings_store.save("market", {"target_countries": ["AE"]}, self.company.id)
        patcher = mock.patch.dict(os.environ, {**KEYS, "NEWSDATA_API_KEY": ""})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_topics_follow_the_companys_market(self):
        r = self.as_user(self.admin).get("/api/v1/news/topics")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["market_label"], "United Arab Emirates")
        self.assertIn("market", [t["key"] for t in r.json()["topics"]])

    def test_news_for_a_topic(self):
        with mock.patch("apps.news.services.rss.fetch", return_value=[_article("Feed item", "https://f.example/1")]):
            r = self.as_user(self.admin).get("/api/v1/news", {"topic": "ai"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual([a["title"] for a in r.json()["articles"]], ["Feed item"])

    def test_unknown_topics_and_extra_parameters_are_refused(self):
        c = self.as_user(self.admin)
        self.assertEqual(c.get("/api/v1/news", {"topic": "gossip"}).status_code, 422)
        self.assertEqual(c.get("/api/v1/news", {"topic": "ai", "page": "2"}).status_code, 422)

    def test_signed_out_people_get_nothing(self):
        from rest_framework.test import APIClient

        self.assertIn(APIClient().get("/api/v1/news/topics").status_code, (401, 403))
