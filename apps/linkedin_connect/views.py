"""A page's connection to LinkedIn's Community Management API (apps/linkedin_connect/services/connection.py).

GET    accounts/<id>/linkedin          connection and sync status (everyone in the company)
POST   accounts/<id>/linkedin/connect  LinkedIn's sign-in address (owner)
GET    linkedin/callback               LinkedIn sends the browser back here (must match the developer app's redirect URL)
POST   accounts/<id>/linkedin/page     choose which of the member's pages it is (owner)
POST   accounts/<id>/linkedin/sync     sync now, or only if due when the app opens (owner and admins)
DELETE accounts/<id>/linkedin          disconnect (owner)
GET    linkedin/usage                  API calls today against the daily budget, per day, the last sync
POST   linkedin/scheduled              the outside timer: post what is due (SCHEDULER_TOKEN, no sign-in; unversioned,
                                       see config/urls.py)
"""

import hmac
from urllib.parse import urlencode

from django.http import HttpResponseRedirect, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.permissions import check_account, require_superadmin
from apps.linkedin_connect.serializers import ChoosePageSerializer, SyncSerializer
from apps.linkedin_connect.services import connection as li
from apps.linkedin_connect.services import usage as linkedin_usage
from apps.publishing import services as linkedin_publish
from common.conf import FRONTEND_URL, scheduler_token
from common.errors import fail
from common.params import validate
from core.models import Account


def _account(request, account_id: int) -> Account:
    check_account(request.user, account_id)
    return Account.objects.get(id=account_id)


def _run(fn, *args):
    try:
        return fn(*args)
    except li.LinkedInError as e:
        fail(e.status, e.message)


@api_view(["GET", "DELETE"])
def connection(request, account_id: int):
    account = _account(request, account_id)
    if request.method == "DELETE":
        require_superadmin(request.user)
        li.disconnect(account)
    return Response(li.status(account))


@api_view(["POST"])
def connect(request, account_id: int):
    require_superadmin(request.user)
    account = _account(request, account_id)
    return Response({"url": _run(li.start, request.user.id, account)})


@api_view(["POST"])
def choose_page(request, account_id: int):
    require_superadmin(request.user)
    account = _account(request, account_id)
    _run(li.choose, account, validate(ChoosePageSerializer, request.data)["urn"])
    return Response(li.status(account))


@api_view(["POST"])
def sync(request, account_id: int):
    account = _account(request, account_id)
    body = validate(SyncSerializer, request.data)
    if body["only_if_due"]:
        _run(li.start_sync, account, True)
    else:
        _run(li.start_manual_sync, account)
    return Response(li.status(account))


@api_view(["GET"])
def usage(request):
    return Response(linkedin_usage.summary(request.user.company_id))


def callback(request):
    """Public: the browser arrives from LinkedIn. The state ties it to the owner who started (single use, 10 minutes)."""
    try:
        account_id, outcome = li.finish(request.GET.dict())
    except li.LinkedInError as e:
        query = {"tab": "general", "linkedin_error": e.message}
    else:
        query = {"tab": "general", "linkedin": outcome, "account": str(account_id)}
    return HttpResponseRedirect(f"{FRONTEND_URL}/settings?{urlencode(query)}")


@csrf_exempt
@require_POST
def scheduled(request):
    """Public address for the outside timer (cron-job.org, every 5 minutes), which sends the shared token. The hosting
    has no scheduler, so without it nothing is posted at its planned time."""
    token = scheduler_token()
    given = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(given.encode(), token.encode()):
        return JsonResponse({"detail": "Not allowed."}, status=403)
    return JsonResponse(linkedin_publish.publish_due())
