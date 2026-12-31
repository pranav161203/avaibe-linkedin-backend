"""The team's shared decisions on suggestions and Claude ideas (Implemented / Later / Not implemented), and the record
of implemented and not-implemented suggestions with their before / after numbers and the team's verdict."""

from datetime import timedelta

from rest_framework.decorators import api_view
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from apps.accounts.auth.permissions import allowed_account_ids, check_account
from apps.recommendations.serializers import CheckSerializer, DecisionSerializer, SuggestionDecisionSerializer, VerdictSerializer
from apps.recommendations.services import decisions as suggestion_decisions
from apps.recommendations.services import detect
from apps.recommendations.services import tracking as suggestion_tracking
from common.params import int_param, validate
from common.timeutil import now_utc
from core.models import SuggestionDecision, SuggestionRecord

LATER_DAYS = 7  # "Later" hides an item for a week, then it comes back


def _out(d: SuggestionDecision) -> dict:
    return SuggestionDecisionSerializer(d).data


@api_view(["GET", "PUT"])
def decisions(request):
    user = request.user
    if request.method == "GET":
        account_id = int_param(request, "account_id", required=True)
        check_account(user, account_id)
        # Expired "Later", old "Implemented"/"Not implemented" and decisions on replaced Claude runs are removed first
        suggestion_decisions.tidy(account_id)
        return Response([_out(d) for d in SuggestionDecision.objects.filter(account_id=account_id)])

    body = validate(DecisionSerializer, request.data)
    account_id, key, status = body["account_id"], body["key"], body["status"]
    check_account(user, account_id)
    previous = SuggestionDecision.objects.filter(account_id=account_id, key=key).values_list("status", flat=True).first()
    suggestion_tracking.record_decision(account_id, key, previous, status, user.id, body["title"], body["area"])
    if status is None:
        SuggestionDecision.objects.filter(account_id=account_id, key=key).delete()
        return Response({"key": key, "status": None})
    d, _ = SuggestionDecision.objects.update_or_create(
        account_id=account_id,
        key=key,
        defaults={
            "status": status,
            "until": now_utc() + timedelta(days=LATER_DAYS) if status == "later" else None,
            "decided_by_id": user.id,
        },
    )
    return Response(_out(d))


@api_view(["POST"])
def check(request):
    """Move suggestions the team followed, or that the data no longer shows, to Tracking by themselves."""
    body = validate(CheckSerializer, request.data)
    check_account(request.user, body["account_id"])
    return Response({"moved": detect.check(body["account_id"], [dict(i) for i in body["items"]])})


@api_view(["GET"])
def records(request):
    """Implemented and not-implemented suggestions, newest first, with before / after numbers for implemented ones."""
    account_id = int_param(request, "account_id", required=True)
    check_account(request.user, account_id)
    return Response(suggestion_tracking.records(account_id))


@api_view(["PUT"])
def record(request, record_id: int):
    """The team's verdict on an implemented suggestion: worked, no change, didn't work (or cleared), with a note."""
    rec = SuggestionRecord.objects.filter(id=record_id, account_id__in=allowed_account_ids(request.user)).first()
    if rec is None:
        raise NotFound("Not found")
    check_account(request.user, rec.account_id)
    body = validate(VerdictSerializer, request.data)
    rec = suggestion_tracking.set_verdict(rec, body["verdict"], body["note"], request.user.id)
    return Response(suggestion_tracking.record_out(rec))
