from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.permissions import check_account, require_superadmin
from apps.ai import llm
from apps.ai.services import usage as ai_usage
from apps.workspace.services import market, settings_store
from common.constants.ai import AI_PROVIDERS
from common.errors import fail
from common.params import int_param

EDITABLE_SECTIONS = {"segments", "performance", "brand", "market"}


def _section(section: str) -> str:
    if section not in EDITABLE_SECTIONS:
        fail(422, f"Section must be one of: {', '.join(sorted(EDITABLE_SECTIONS))}")
    return section


def _company_id(request) -> int:
    """Settings always belong to the signed-in person's own company."""
    return request.user.company_id


@api_view(["GET"])
def get_settings(request):
    company_id = _company_id(request)
    return Response(
        {
            "company_id": company_id,
            "current": settings_store.all_settings(company_id),
            "defaults": settings_store.DEFAULTS,
            "market": market.profile(company_id),
        }
    )


@api_view(["PUT"])
def save_section(request, section: str):
    require_superadmin(request.user)
    _section(section)
    try:
        return Response(settings_store.save(section, request.data, _company_id(request), request.user.id))
    except settings_store.SettingsError as e:
        fail(400, e.first())
    except TypeError:
        fail(422, "Expected a JSON object")


@api_view(["POST"])
def reset_section(request, section: str):
    require_superadmin(request.user)
    return Response(settings_store.reset(_section(section), _company_id(request)))


@api_view(["GET"])
def ai_status(request):
    """Which AI service is used and whether it is configured, and what's left today (the service's daily allowance;
    with ?account_id, each feature's runs for that page against its limit). Never returns the key itself.
    The key hint and usage (this company's, with cost, by feature and by day) are for the super admin only."""
    superadmin = request.user.is_superadmin
    account_id = int_param(request, "account_id")
    if account_id is not None:
        check_account(request.user, account_id)
    provider = llm.provider()
    return Response(
        {
            "provider": provider,
            "provider_label": AI_PROVIDERS[provider]["label"],
            "web_search": llm.searches_web(),
            "configured": llm.configured(),
            "model": llm.model(),
            "daily_limit_per_account": ai_usage.DAILY_RUN_LIMIT,
            "today": {
                "service": ai_usage.service_today(),
                "page": ai_usage.page_today(account_id) if account_id is not None else None,
            },
            "key_hint": llm.key_hint() if superadmin else None,
            "usage": ai_usage.usage_summary(request.user.company_id) if superadmin else None,
        }
    )
