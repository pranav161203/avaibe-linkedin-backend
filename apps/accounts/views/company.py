"""The signed-in person's own company: everyone in it can read it, only its super admin changes its details.
Someone without a company creates theirs here (sign-up page 2, or "Add company" in the app) and becomes its super
admin. A company is never visible to another company. The rules are in apps/accounts/services/companies.py."""

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.authentication import without_company
from apps.accounts.auth.permissions import require_superadmin
from apps.accounts.serializers import CompanyOutSerializer, CompanySerializer, CompanyUpdateSerializer, DeleteCompanySerializer
from apps.accounts.services import account_deletion, setup
from apps.accounts.services import companies as company_service
from common.errors import fail
from common.params import validate
from core.models import Company, User


def company_out(c: Company) -> dict:
    return CompanyOutSerializer(c).data


@without_company()
@api_view(["GET", "POST", "PUT"])
def my_company(request):
    if request.method == "POST":
        body = validate(CompanySerializer, request.data)
        c = company_service.create_for(User.objects.get(id=request.user.id), dict(body))
        return Response(company_out(Company.objects.select_related("created_by", "updated_by").get(id=c.id)), status=201)
    if request.user.company_id is None:
        fail(404, "You have not added a company yet")
    c = Company.objects.select_related("created_by", "updated_by").get(id=request.user.company_id)
    if request.method == "PUT":
        require_superadmin(request.user)
        body = validate(CompanyUpdateSerializer, request.data)
        company_service.update(c, dict(body), request.user.id)
        c = Company.objects.select_related("created_by", "updated_by").get(id=c.id)
    return Response(company_out(c))


@api_view(["POST"])
def delete_company(request):
    """The super admin deletes the company and everything in it, and keeps their own account."""
    body = validate(DeleteCompanySerializer, request.data)
    return Response(account_deletion.delete_company(request.user.id, body["password"], body["company_name"]))


@api_view(["GET"])
def company_setup(request):
    """The new company's first steps and which are done (Dashboard checklist)."""
    return Response(setup.progress(request.user.company_id))
