"""Decisions on suggestions, and tracking whether implemented ones worked."""

from django.urls import path

from apps.recommendations import views as decisions

urlpatterns = [
    path("suggestions/decisions", decisions.decisions),
    path("suggestions/records", decisions.records),
    path("suggestions/records/<int:record_id>", decisions.record),
]
