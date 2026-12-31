"""Targeted posts: a planned post can be shown in the feed only to the page's followers in chosen countries."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0052_planned_post_images"),
    ]

    operations = [
        migrations.AddField(model_name="plannedpost", name="target_geos", field=models.JSONField(blank=True, default=list)),
    ]
