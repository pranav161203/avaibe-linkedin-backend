"""Connecting a page to LinkedIn's API, syncing it, and API usage. The OAuth callback is in config/urls.py: its
address is registered on LinkedIn's developer app, so it is not versioned."""

from django.urls import path

from apps.linkedin_connect import views as linkedin

urlpatterns = [
    path("accounts/<int:account_id>/linkedin", linkedin.connection),
    path("accounts/<int:account_id>/linkedin/connect", linkedin.connect),
    path("accounts/<int:account_id>/linkedin/page", linkedin.choose_page),
    path("accounts/<int:account_id>/linkedin/sync", linkedin.sync),
    path("linkedin/usage", linkedin.usage),
]
