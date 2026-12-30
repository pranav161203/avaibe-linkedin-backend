"""Image posts can carry several images (LinkedIn's multi-image post, 2 to 20). The single image_file / image_alt pair
becomes one list, images = [{"file", "alt"}]; an existing image becomes the first entry."""

from django.db import migrations, models


def to_list(apps, schema_editor):
    PlannedPost = apps.get_model("core", "PlannedPost")
    for p in PlannedPost.objects.exclude(image_file__isnull=True).exclude(image_file=""):
        p.images = [{"file": p.image_file, "alt": p.image_alt or None}]
        p.save(update_fields=["images"])


def to_single(apps, schema_editor):
    PlannedPost = apps.get_model("core", "PlannedPost")
    for p in PlannedPost.objects.exclude(images=[]):
        first = p.images[0]
        p.image_file, p.image_alt = first["file"], first.get("alt")
        p.save(update_fields=["image_file", "image_alt"])


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0051_suggestion_auto_tracking"),
    ]

    operations = [
        migrations.AddField(model_name="plannedpost", name="images", field=models.JSONField(blank=True, default=list)),
        migrations.RunPython(to_list, to_single),
        migrations.RemoveField(model_name="plannedpost", name="image_file"),
        migrations.RemoveField(model_name="plannedpost", name="image_alt"),
    ]
