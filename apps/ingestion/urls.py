"""Importing posts from a CSV file or a LinkedIn export."""

from django.urls import path

from apps.ingestion import views as imports

urlpatterns = [
    path("import/template", imports.template),
    path("import/csv", imports.import_csv),
    path("import/linkedin-export", imports.import_linkedin_export),
]
