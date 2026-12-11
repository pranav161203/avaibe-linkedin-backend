"""Leads and the sales pipeline: enquiries the team records, and how they move to won or lost.
The rules are in apps/leads/services.py."""

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.permissions import allowed_account_ids, check_account
from apps.leads import services as lead_service
from apps.leads.serializers import LeadInSerializer, LeadSerializer
from common.errors import NO_CONTENT, fail
from common.params import int_param, validate
from core.models import Lead


def _out(x: Lead) -> dict:
    return LeadSerializer(x).data


def _save(x: Lead, body: dict, user) -> dict:
    try:
        lead_service.apply(x, {k: v for k, v in body.items() if k != "account_id"}, allowed_account_ids(user))
    except lead_service.LeadError as e:
        fail(422, str(e))
    x.save()
    return _out(Lead.objects.select_related("post").get(id=x.id))


def _get(user, lead_id: int) -> Lead:
    x = Lead.objects.select_related("post").filter(id=lead_id).first()
    if not x or x.account_id not in allowed_account_ids(user):
        fail(404, "Lead not found")
    return x


@api_view(["GET", "POST"])
def leads(request):
    user = request.user
    if request.method == "POST":
        body = validate(LeadInSerializer, request.data)
        check_account(user, body["account_id"])
        return Response(_save(Lead(account_id=body["account_id"]), body, user), status=201)

    account_id = int_param(request, "account_id", required=True)
    check_account(user, account_id)
    return Response(LeadSerializer(Lead.objects.filter(account_id=account_id).select_related("post"), many=True).data)


@api_view(["PUT", "DELETE"])
def lead_detail(request, lead_id: int):
    user = request.user
    x = _get(user, lead_id)
    if request.method == "DELETE":
        x.delete()
        return Response(status=NO_CONTENT)
    body = validate(LeadInSerializer, request.data)
    if body["account_id"] != x.account_id:
        fail(422, "Leads cannot be moved to another account")
    return Response(_save(x, body, user))


@api_view(["POST"])
def lead_replied(request, lead_id: int):
    """One click: the team has replied to this lead now (only the first reply is recorded)."""
    return Response(_out(lead_service.mark_replied(_get(request.user, lead_id))))
