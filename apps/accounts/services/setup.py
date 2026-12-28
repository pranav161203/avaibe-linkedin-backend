"""The first steps a new company takes before the app is useful, each checked against what the company has really
done (nothing is ticked by hand). The Dashboard shows the list until every step is done."""

from apps.workspace.services import settings_store
from common.constants.accounts import SHOWN_KINDS
from common.timeutil import now_utc
from core.models import Account, Invitation, KnowledgeSource, PageConnection, Post, User

# In the order the Dashboard shows them: what the AI needs first, then data, then people
STEPS = ("brand", "audience", "linkedin", "knowledge", "team")


def progress(company_id: int) -> dict:
    """{"steps": [{"key", "done"}], "done": n, "total": n} for the company."""
    brand = settings_store.get("brand", company_id)
    pages = Account.objects.filter(company_id=company_id, kind__in=SHOWN_KINDS)
    done = {
        "brand": bool((brand.get("company_summary") or "").strip() and brand.get("services")),
        "audience": bool(brand.get("target_segments")),
        "linkedin": PageConnection.objects.filter(account__in=pages).exists() or Post.objects.filter(account__in=pages).exists(),
        "knowledge": KnowledgeSource.objects.filter(company_id=company_id).exists(),
        "team": User.objects.filter(company_id=company_id).count() > 1
        or Invitation.objects.filter(company_id=company_id, accepted_at=None, revoked_at=None, expires_at__gt=now_utc()).exists(),
    }
    steps = [{"key": k, "done": done[k]} for k in STEPS]
    return {"steps": steps, "done": sum(s["done"] for s in steps), "total": len(steps)}
