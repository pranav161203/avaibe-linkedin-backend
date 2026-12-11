"""Shared per-account documents for the Brand section: the LinkedIn page checklist and the competitor list."""

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.permissions import check_account
from apps.brand.serializers import KINDS
from common.errors import fail
from common.params import validate
from common.timeutil import as_utc
from core.models import AccountDoc


def _out(kind: str, doc: AccountDoc | None) -> dict:
    return {
        "kind": kind,
        "data": doc.data if doc else KINDS[kind]({}).data,
        "updated_by": doc.updated_by.email if doc and doc.updated_by_id else None,
        "updated_at": as_utc(doc.updated_at).isoformat() if doc else None,
    }


@api_view(["GET", "PUT"])
def account_doc(request, account_id: int, kind: str):
    user = request.user
    if kind not in KINDS:
        fail(404, "Document not found")
    check_account(user, account_id)
    if request.method == "GET":
        return Response(_out(kind, AccountDoc.objects.filter(account_id=account_id, kind=kind).first()))

    serializer = KINDS[kind]
    data = serializer(validate(serializer, request.data)).data  # stored as JSON, with every field (defaults included)
    doc, _ = AccountDoc.objects.update_or_create(
        account_id=account_id,
        kind=kind,
        defaults={"data": data, "updated_by_id": user.id},
    )
    return Response(_out(kind, doc))
