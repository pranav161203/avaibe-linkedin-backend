"""Leads and the sales pipeline."""

from django.urls import path

from apps.leads import views as leads

urlpatterns = [
    path("leads", leads.leads),
    path("leads/<int:lead_id>", leads.lead_detail),
    path("leads/<int:lead_id>/replied", leads.lead_replied),
]
