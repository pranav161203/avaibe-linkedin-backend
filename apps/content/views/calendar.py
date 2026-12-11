"""Content calendar: a page's posts, planned posts, holidays, periods and events for one month-sized window, plus
the posting-time model's advice for each date (apps/content/services/calendar.py)."""

from datetime import date

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.permissions import check_account
from apps.content.services import calendar as cal
from apps.workspace.services import calendar_data
from common.errors import fail
from common.params import int_param
from core.models import Account

MAX_DAYS = 62


@api_view(["GET"])
def calendar(request):
    account_id = int_param(request, "account_id", required=True)
    check_account(request.user, account_id)
    try:
        start = date.fromisoformat(request.query_params["from"])
        end = date.fromisoformat(request.query_params["to"])
    except KeyError, ValueError:
        fail(422, "Start and end dates are required, in YYYY-MM-DD format")
    if start > end or (end - start).days > MAX_DAYS:
        fail(422, f"The start date must precede the end date by no more than {MAX_DAYS} days")

    return Response(cal.month(Account.objects.get(id=account_id), start, end))


MAX_ITEM_DAYS = 400


@api_view(["GET"])
def calendar_items(request):
    """Only the holidays, periods and events between two dates (no posts or advice), for chart markers."""
    try:
        start = date.fromisoformat(request.query_params["from"])
        end = date.fromisoformat(request.query_params["to"])
    except KeyError, ValueError:
        fail(422, "Start and end dates are required, in YYYY-MM-DD format")
    if start > end or (end - start).days > MAX_ITEM_DAYS:
        fail(422, f"The start date must precede the end date by no more than {MAX_ITEM_DAYS} days")
    return Response({"from": start.isoformat(), "to": end.isoformat(), "items": calendar_data.items_between(start, end)})
