"""News from the news APIs whose plans allow few requests (apps/news/services.py, sources in "stored" mode).

Their articles are saved here and served to every company that asks for the same topic and countries, so one request
covers many page views; they are asked again only when the saved ones are older than the source's refresh interval and
its daily / monthly budget allows. Each request is logged in NewsFetch, which is what the budgets count. Shared by
every company: it is public news, with no company or personal data. Kept NEWS_MAX_AGE_DAYS (articles) and
NEWS_FETCH_LOG_DAYS (requests).
"""

from django.db import models


class NewsArticle(models.Model):
    # Which list it belongs to: a hash of topic, scope and countries (apps.news.services.feed_key)
    feed_key = models.CharField(max_length=64)
    provider = models.CharField(max_length=20)  # newsdata | gnews | currents | apitube
    topic = models.CharField(max_length=30)
    scope = models.CharField(max_length=10)  # world | market
    countries = models.CharField(max_length=40, blank=True, default="")  # "AE,SA" for a market, "" worldwide
    url = models.URLField(max_length=1000)
    title = models.CharField(max_length=500)
    source = models.CharField(max_length=200)  # the publisher's name
    published_at = models.DateTimeField(null=True, blank=True)
    summary = models.TextField(blank=True, default="")
    image = models.URLField(max_length=1000, null=True, blank=True)
    fetched_at = models.DateTimeField()

    class Meta:
        db_table = "news_articles"
        constraints = [models.UniqueConstraint(fields=["feed_key", "provider", "url"], name="news_article_once_per_list")]
        indexes = [models.Index(fields=["feed_key", "-published_at"], name="news_article_list")]


class NewsFetch(models.Model):
    """One request to a news API, successful or not: the budgets (per day, per month, per window) count these."""

    provider = models.CharField(max_length=20)
    feed_key = models.CharField(max_length=64)
    fetched_at = models.DateTimeField()
    ok = models.BooleanField()
    articles = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=100, blank=True, default="")  # why it failed: limit reached, not available

    class Meta:
        db_table = "news_fetches"
        indexes = [
            models.Index(fields=["provider", "fetched_at"], name="news_fetch_budget"),
            models.Index(fields=["feed_key", "provider", "fetched_at"], name="news_fetch_last"),
        ]
