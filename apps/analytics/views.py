from datetime import date

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.permissions import check_account
from apps.analytics.serializers import SimilarSerializer
from apps.analytics.services import performance as a
from apps.analytics.services import reports, similar
from apps.recommendations.services import rules as sugg
from common.constants.posts import CHECKPOINT_HOURS
from common.errors import fail
from common.params import choice_param, int_param, validate

CHECKPOINT_Q = list(CHECKPOINT_HOURS) + ["latest"]


def _posts(request):
    """Every analytics endpoint goes through here: checks the person may see this account, then loads its posts."""
    account_id = int_param(request, "account_id", required=True)
    check_account(request.user, account_id)
    # Optional time range (the Data page's "Time range"): the last N days, or custom dates from/to (local dates, inclusive)
    days = int_param(request, "days")
    if days is not None and not 1 <= days <= 3650:
        fail(422, "Days must be between 1 and 3650")
    try:
        start = date.fromisoformat(request.query_params["from"]) if request.query_params.get("from") else None
        end = date.fromisoformat(request.query_params["to"]) if request.query_params.get("to") else None
    except ValueError:
        fail(422, "Start and end must be dates in YYYY-MM-DD format")
    if start and end and start > end:
        fail(422, "The start date must be on or before the end date")
    return a.in_range(a.load_posts(account_id), days, start, end)


def _cp(request) -> str:
    return choice_param(request, "checkpoint", CHECKPOINT_Q, "24h")


@api_view(["GET"])
def overview(request):
    return Response(reports.overview(_posts(request), _cp(request)))


@api_view(["GET"])
def suggestions(request):
    """Explained next steps: what / when / who / why / boost / risk / confidence / how to measure."""
    return Response(sugg.build(_posts(request)))


@api_view(["POST"])
def similar_posts(request):
    """Past posts on the same topic as each idea, and how they did (read-only; POST only because of the body size)."""
    body = validate(SimilarSerializer, request.data)
    check_account(request.user, body["account_id"])
    return Response(similar.find_similar(body["account_id"], [dict(q) for q in body["queries"]]))


@api_view(["GET"])
def due_snapshots(request):
    return Response(reports.due_snapshots(_posts(request)))
