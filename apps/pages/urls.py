"""The LinkedIn company pages a company tracks (the Account model), and their audience."""

from django.urls import path

from apps.pages.views import audience, pages

urlpatterns = [
    path("accounts", pages.accounts),
    path("accounts/<int:account_id>", pages.account),
    path("accounts/<int:account_id>/page-audience", audience.page_audience),
    path("accounts/<int:account_id>/page-daily", audience.page_daily),
    path("accounts/<int:account_id>/target-countries", audience.target_countries),
]
