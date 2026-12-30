"""Posts, the planner and the calendar."""

from django.urls import path

from apps.content.views import calendar, plan_import, planner, posts

urlpatterns = [
    path("posts", posts.posts),
    path("posts/<int:post_id>", posts.post_detail),
    path("posts/<int:post_id>/snapshots/<str:checkpoint>", posts.snapshot),
    path("posts/<int:post_id>/audience", posts.audience),
    path("calendar", calendar.calendar),
    path("calendar/items", calendar.calendar_items),
    path("planner", planner.planned),
    path("planner/import/template", plan_import.template),
    path("planner/import", plan_import.import_plan),
    path("planner/<int:planned_id>", planner.planned_detail),
    path("planner/<int:planned_id>/images", planner.planned_images),
    path("planner/<int:planned_id>/images/<str:image_id>", planner.planned_image),
    path("planner/<int:planned_id>/media", planner.planned_media),
    path("planner/<int:planned_id>/mark-posted", planner.mark_posted),
    path("planner/<int:planned_id>/publish", planner.publish),
    path("planner/<int:planned_id>/approve", planner.approve),
    path("planner/<int:planned_id>/unapprove", planner.unapprove),
]
