"""Creating a company (sign-up page 2, or "Add company" in the app) and changing its details (its super admin; the
views check that). Pausing a company is platform upkeep, done by staff in the database screens (/admin)."""

from django.db import transaction
from django.utils.text import slugify

from apps.accounts.services import AuthError
from apps.workspace.services import settings_store
from common.audit import stamp
from common.constants.accounts import SHOWN_KINDS
from core.models import Account, Company, User

FIELDS = ("name", "website", "country", "industry")


def _unique_slug(name: str, exclude: int | None = None) -> str:
    base = slugify(name)[:50] or "company"
    slug, n = base, 2
    while Company.objects.filter(slug=slug).exclude(id=exclude).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


def create(data: dict, actor_id: int | None) -> Company:
    c = Company(**{k: data.get(k) for k in FIELDS if k in data}, slug=_unique_slug(data["name"]))
    stamp(c, actor_id, created=True)
    c.save()
    return c


def create_for(user: User, data: dict) -> Company:
    """A person without a company adds theirs (sign-up page 2, or "Add company" in the app): they become its super
    admin. One company per person. data["linkedin_url"] becomes the company's first tracked LinkedIn page (and the
    page the app opens on). data["target_countries"] / ["target_industries"], when given, start the
    company's market profile; both are optional and can be set later in Settings -> Market."""
    linkedin_url = data.pop("linkedin_url")
    market = {k: v for k in ("target_countries", "target_industries") if (v := data.pop(k, None))}
    with transaction.atomic():
        user = User.objects.select_for_update().get(id=user.id)
        if user.company_id:
            raise AuthError("has_company", "You already belong to a company", status=409)
        c = create(data, user.id)
        page = Account.objects.create(name=c.name, kind="company", linkedin_url=linkedin_url, company=c)
        Company.objects.filter(id=c.id).update(super_admin_id=user.id, default_account=page)
        user.company = c
        stamp(user, user.id)
        user.save(update_fields=["company", "updated_by", "updated_at"])
        c.super_admin_id = user.id
        if market:
            try:
                settings_store.save("market", market, c.id, user.id)
            except settings_store.SettingsError as e:
                raise AuthError("bad_market", e.errors[0]["msg"], status=400) from e
    return c


def update(c: Company, data: dict, actor_id: int | None) -> Company:
    """data: the fields that were sent (website and industry may be cleared with None)."""
    data = {k: v for k, v in data.items() if v is not None or k in ("website", "industry")}
    for k in FIELDS:
        if k in data:
            setattr(c, k, data[k])
    if "default_account_id" in data:
        if not Account.objects.filter(id=data["default_account_id"], company=c, kind__in=SHOWN_KINDS).exists():
            raise AuthError("bad_account", "Account not found", status=404)
        c.default_account_id = data["default_account_id"]
    stamp(c, actor_id)
    c.save()
    return c


def _check_link_free(company_id: int, url: str, except_id: int | None = None) -> None:
    """Each LinkedIn page once per company: its link is the page's identity."""
    if Account.objects.filter(company_id=company_id, linkedin_url=url).exclude(id=except_id).exists():
        raise AuthError("page_exists", "That LinkedIn page is already added.", status=409)


def add_page(company_id: int, data: dict) -> Account:
    """A LinkedIn page the company starts tracking."""
    _check_link_free(company_id, data["linkedin_url"])
    return Account.objects.create(**data, company_id=company_id)


def edit_page(company_id: int, account_id: int, data: dict) -> Account:
    """A page's name and LinkedIn link."""
    page = Account.objects.filter(company_id=company_id, id=account_id, kind__in=SHOWN_KINDS).first()
    if page is None:
        raise AuthError("not_found", "Page not found.", status=404)
    _check_link_free(company_id, data["linkedin_url"], page.id)
    page.name, page.linkedin_url = data["name"], data["linkedin_url"]
    page.save(update_fields=["name", "linkedin_url"])
    return page
