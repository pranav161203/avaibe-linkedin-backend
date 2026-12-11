"""URLs for tests: the app's routes plus the mock LinkedIn API (normally only mounted when MOCK_LINKEDIN=1)."""

from django.urls import include, path

from config.urls import urlpatterns as app_urlpatterns

urlpatterns = [
    *app_urlpatterns,
    path("mock-linkedin/", include("dev_tools.mock_linkedin.urls")),
]
