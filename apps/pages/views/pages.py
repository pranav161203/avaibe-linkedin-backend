from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.authentication import without_company
from apps.accounts.auth.permissions import allowed_account_ids, check_account, require_superadmin
from apps.accounts.services import account_deletion
from apps.accounts.services import companies as company_service
from apps.pages.serializers import PageEditSerializer, PageInSerializer, PageSerializer
from common.errors import NO_CONTENT
from common.params import validate
from core.models import Account


@without_company(reads_only=True)
@api_view(["GET", "POST"])
def accounts(request):
    if request.method == "GET":
        # Only the person's own company's accounts
        ids = allowed_account_ids(request.user)
        return Response(PageSerializer(Account.objects.filter(id__in=ids).order_by("id"), many=True).data)
    require_superadmin(request.user)
    acc = company_service.add_page(request.user.company_id, dict(validate(PageInSerializer, request.data)))
    return Response(PageSerializer(acc).data, status=201)


@api_view(["PUT", "DELETE"])
def account(request, account_id: int):
    """Change a page's name and link, or remove the page with everything under it (super admin)."""
    require_superadmin(request.user)
    check_account(request.user, account_id)  # 404 for another company's page, before its details are checked
    if request.method == "DELETE":
        account_deletion.remove_page(request.user.company_id, account_id)
        return Response(status=NO_CONTENT)
    acc = company_service.edit_page(request.user.company_id, account_id, dict(validate(PageEditSerializer, request.data)))
    return Response(PageSerializer(acc).data)
