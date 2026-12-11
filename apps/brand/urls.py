"""The Brand screen: the company knowledge base and each page's shared documents (checklist, competitors)."""

from django.urls import path

from apps.brand.views import docs, knowledge

urlpatterns = [
    path("knowledge", knowledge.sources),
    path("knowledge/search", knowledge.search),
    path("knowledge/<int:source_id>", knowledge.source_detail),
    path("accounts/<int:account_id>/docs/<str:kind>", docs.account_doc),
]
