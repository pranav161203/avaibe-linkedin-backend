"""Targeted posts by industry and seniority too: a planned post can be shown in the feed only to the page's followers in
chosen industries and at chosen seniority levels, alongside the countries of 0053."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0053_planned_post_target_geos"),
    ]

    operations = [
        migrations.AddField(model_name="plannedpost", name="target_industries", field=models.JSONField(blank=True, default=list)),
        migrations.AddField(model_name="plannedpost", name="target_seniorities", field=models.JSONField(blank=True, default=list)),
    ]
