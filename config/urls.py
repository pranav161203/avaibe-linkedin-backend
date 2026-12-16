"""Every route. The app's API is versioned: /api/v1/... Four addresses stay unversioned because something outside
this repo points at them: the health check (Render, Docker), the two OAuth callbacks (registered with Microsoft and on
LinkedIn's developer app) and the scheduled-posting timer (the job on cron-job.org)."""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from apps.accounts.views import auth as accounts_views
from apps.linkedin_connect import views as linkedin_views
from apps.ops import views as ops_views

# The database screens use Django's own login (email + password), and only staff get in (users.is_staff, set with
# `manage.py grant_staff`). They are platform upkeep, not part of the app.
admin.site.site_header = "avaibe · LinkedIn Intelligence admin"
admin.site.site_title = "avaibe admin"
admin.site.index_title = "Data and team"

API_V1 = [
    path("", include("apps.accounts.urls")),
    path("", include("apps.workspace.urls")),
    path("", include("apps.pages.urls")),
    path("", include("apps.brand.urls")),
    path("", include("apps.linkedin_connect.urls")),
    path("", include("apps.content.urls")),
    path("", include("apps.analytics.urls")),
    path("", include("apps.recommendations.urls")),
    path("", include("apps.ai.urls")),
    path("", include("apps.ingestion.urls")),
    path("", include("apps.leads.urls")),
    path("", include("apps.news.urls")),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include(API_V1)),
    path("api/health", ops_views.health),
    path("api/auth/callback", accounts_views.callback),  # the redirect URI registered with Microsoft
    path("api/linkedin/callback", linkedin_views.callback),  # the redirect URL on LinkedIn's developer app
    path("api/linkedin/scheduled", linkedin_views.scheduled),  # the outside timer (cron-job.org; SCHEDULER_TOKEN, no sign-in)
]

# Local stand-in for LinkedIn's API with dummy data (dev_tools/mock_linkedin). Only when MOCK_LINKEDIN=1, never in production.
if settings.MOCK_LINKEDIN:
    urlpatterns.append(path("mock-linkedin/", include("dev_tools.mock_linkedin.urls")))
