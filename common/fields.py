"""The cleaning rules behind the request fields (common/serializer_fields.py), written once: email, phone, LinkedIn
company link, names. Plain functions: they raise ValueError with the message the person sees."""

import re

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email

URL_PATTERN = r"^https?://\S+$"


# ---- cleaning rules
def clean_email(v: str) -> str:
    """A properly formed address (Django's standard check: one @, a real domain with a dot, no empty parts), lowercased.
    Whether the domain can receive mail is checked before sending (apps/accounts/services/addresses.py)."""
    v = v.strip().lower()
    try:
        validate_email(v)
    except DjangoValidationError:
        raise ValueError("Enter a valid email address") from None
    return v


def clean_phone(v: str) -> str:
    """International format: + then country code and number (8 to 15 digits). "00" is read as "+"; spaces, dashes,
    dots and brackets are ignored."""
    v = re.sub(r"[\s\-().]", "", v or "")
    if v.startswith("00"):
        v = "+" + v[2:]
    if not re.fullmatch(r"\+[1-9]\d{7,14}", v):
        raise ValueError("Enter your mobile number with the country code, for example +971 50 123 4567")
    return v


def clean_linkedin_company_url(v: str | None) -> str | None:
    """A LinkedIn company page, as https://www.linkedin.com/company/<name>/. Accepts the bare name, or the link with
    or without https:// and www. A personal profile (/in/...) or another site is refused."""
    v = (v or "").strip()
    if not v:
        return None
    m = re.match(r"^(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/company/([A-Za-z0-9\-_%.]+)/?(?:[?#].*)?$", v, re.I)
    name = m.group(1) if m else (v if re.fullmatch(r"[A-Za-z0-9\-_%.]+", v) else None)
    if not name:
        raise ValueError("Enter your company’s LinkedIn page, for example linkedin.com/company/your-company")
    return f"https://www.linkedin.com/company/{name}/"


def required_linkedin_company_url(v: str) -> str:
    """As clean_linkedin_company_url, but the link must be given: every tracked page has one."""
    url = clean_linkedin_company_url(v)
    if url is None:
        raise ValueError("Enter the page’s LinkedIn link, for example linkedin.com/company/your-company")
    return url


def one_line(v: str) -> str:
    """Spaces collapsed, ends trimmed: "  Sara   Khan " -> "Sara Khan"."""
    return " ".join(v.split())


# A name: letters (any alphabet), with spaces, hyphens, apostrophes and dots between them: "Anne-Marie", "O'Brien",
# "J. R.", "محمد". No digits or other symbols.
NAME_PATTERN = re.compile(r"[^\W\d_](?:[^\W\d_]|[ .'’-])*")


def required_name(v: str) -> str:
    v = one_line(v)
    if not v:
        raise ValueError("This field is required")
    if not NAME_PATTERN.fullmatch(v):
        raise ValueError("Use letters only")
    return v
