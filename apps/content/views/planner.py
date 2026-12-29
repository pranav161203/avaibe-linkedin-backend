"""Publishing queue: draft -> approved -> published. Posts go on LinkedIn through the app (text, image, link, poll: Post
now, or by itself at the planned time) or by hand, then marked as posted. The rules are in
apps/content/services/planner.py and apps/publishing/services.py."""

from django.http import FileResponse
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.permissions import allowed_account_ids, check_account
from apps.content.serializers import MarkPostedSerializer, PlannedPostInSerializer, PlannedPostSerializer, planned_fields
from apps.content.services import planner
from apps.content.services.planner import PlannerError
from apps.publishing import services as linkedin_publish
from apps.recommendations.services import detect
from common.conf import UPLOAD_DIR
from common.errors import NO_CONTENT, fail
from common.params import int_param, validate
from core.models import PlannedPost


def _out(p: PlannedPost) -> dict:
    return PlannedPostSerializer(p).data


def _get(planned_id: int, user) -> PlannedPost:
    p = PlannedPost.objects.filter(id=planned_id).first()
    if not p or p.account_id not in allowed_account_ids(user):
        fail(404, "Planned post not found")
    return p


def _do(action, *args) -> Response:
    """Run a planner step and answer with the post, or with the step's own status and message."""
    try:
        return Response(_out(action(*args)))
    except PlannerError as e:
        fail(e.status, str(e))


@api_view(["GET", "POST"])
def planned(request):
    user = request.user
    if request.method == "POST":
        data = planned_fields(validate(PlannedPostInSerializer, request.data))
        check_account(user, data["account_id"])
        idea = data.pop("suggestion_key", None)
        p = PlannedPost.objects.create(**data, status="draft")
        if idea:
            detect.idea_used(p.account_id, idea, p.topic or p.caption.split("\n")[0][:300])
        return Response(_out(p), status=201)

    account_id = int_param(request, "account_id", required=True)
    check_account(user, account_id)
    rows = sorted(PlannedPost.objects.filter(account_id=account_id), key=planner.sort_key)
    return Response(PlannedPostSerializer(rows, many=True).data)


@api_view(["PUT", "DELETE"])
def planned_detail(request, planned_id: int):
    user = request.user
    p = _get(planned_id, user)
    if request.method == "DELETE":
        planner.delete(p)
        return Response(status=NO_CONTENT)
    data = planned_fields(validate(PlannedPostInSerializer, request.data))
    data.pop("suggestion_key", None)
    check_account(user, data["account_id"])
    return _do(planner.update, p, data)


def _file(p: PlannedPost, name: str | None, download_name: str | None = None) -> FileResponse:
    if not name or not (UPLOAD_DIR / name).exists():
        fail(404, "File not found")
    return FileResponse(open(UPLOAD_DIR / name, "rb"), **({"filename": download_name} if download_name else {}))


@api_view(["GET", "POST", "DELETE"])
def planned_image(request, planned_id: int):
    p = _get(planned_id, request.user)
    if request.method == "GET":
        return _file(p, p.image_file)
    return _do(planner.set_image, p, request.FILES.get("file"), request.method == "DELETE")


@api_view(["GET", "POST", "DELETE"])
def planned_media(request, planned_id: int):
    """The carousel PDF or video, kept so the team can review it before someone posts it by hand."""
    p = _get(planned_id, request.user)
    if request.method == "GET":
        return _file(p, p.media_file, p.media_name or p.media_file)
    return _do(planner.set_media, p, request.FILES.get("file"), request.method == "DELETE")


@api_view(["POST"])
def mark_posted(request, planned_id: int):
    """After an approved post was put on LinkedIn by hand: record it, and start tracking it."""
    p = _get(planned_id, request.user)
    return _do(planner.mark_posted, p, validate(MarkPostedSerializer, request.data)["post_url"])


@api_view(["POST"])
def publish(request, planned_id: int):
    """Post now: the app posts the draft or approved post on the company page, then tracks it in Data."""
    return _do(linkedin_publish.publish, _get(planned_id, request.user))


@api_view(["POST"])
def approve(request, planned_id: int):
    """Approve; {"now": true} = it goes out now, {"auto": true} = the app posts it at its planned time."""
    return _do(linkedin_publish.approve, _get(planned_id, request.user), bool(request.data.get("now")), bool(request.data.get("auto")))


@api_view(["POST"])
def unapprove(request, planned_id: int):
    return _do(planner.unapprove, _get(planned_id, request.user))
