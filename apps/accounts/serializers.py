"""What the accounts endpoints accept and return: signing in, passwords, deleting your account, creating an account
("Create an account" page 1 and its emailed confirmation, joining by invitation) (apps/accounts/views/auth.py), and the
company and its team (page 2 "Add company", company details, members, invitations) (views/company.py, views/team.py)."""

from datetime import date

from rest_framework import serializers

from common.constants.markets import MAX_TARGET_COUNTRIES, MAX_TARGET_INDUSTRIES
from common.constants.people import GENDERS, MIN_SIGNUP_AGE, PASSWORD_MAX_LENGTH
from common.fields import URL_PATTERN, one_line
from common.serializer_fields import (
    EmailField,
    IsoDateTimeField,
    LinkedInCompanyUrlField,
    LinkTokenField,
    PasswordField,
    PersonNameField,
    PhoneField,
    StrictSerializer,
    choice,
)
from core.models import Company, Invitation, User

# ---- signing in, passwords, deleting your account


class LoginSerializer(StrictSerializer):
    # not cleaned strictly: a mistyped address gets the usual "don't match" reply
    email = serializers.CharField(min_length=3, max_length=320)
    password = PasswordField()

    def validate_email(self, v: str) -> str:
        return v.strip().lower()


class PasswordChangeSerializer(StrictSerializer):
    # empty when the account has no password yet (Microsoft only)
    current = serializers.CharField(required=False, default="", allow_blank=True, max_length=PASSWORD_MAX_LENGTH, trim_whitespace=False)
    new = PasswordField()


class PasswordResetRequestSerializer(StrictSerializer):
    email = EmailField()


class PasswordResetSerializer(StrictSerializer):
    """Choosing a new password from a reset link."""

    token = LinkTokenField()
    password = PasswordField()


class DeleteAccountSerializer(StrictSerializer):
    """Deleting your own account: the current password (Microsoft-only accounts: the email), and for the company's
    super admin the company's name too."""

    password = serializers.CharField(min_length=1, max_length=320, trim_whitespace=False)
    company_name = serializers.CharField(required=False, default="", allow_blank=True, max_length=200, trim_whitespace=False)


# ---- creating an account


class PersonalDetailsSerializer(StrictSerializer):
    """The personal details asked on sign-up (also when joining by invitation)."""

    first_name = PersonNameField()
    last_name = PersonNameField()
    date_of_birth = serializers.DateField()
    gender = choice(GENDERS)
    gender_custom = serializers.CharField(required=False, default="", allow_blank=True, max_length=50)
    phone = PhoneField(min_length=4, max_length=30)

    def validate_gender_custom(self, v: str) -> str:
        return one_line(v)

    def validate_date_of_birth(self, v: date) -> date:
        today = date.today()
        if v > today or v.year < 1900:
            raise serializers.ValidationError("Enter a valid date of birth")
        age = today.year - v.year - ((today.month, today.day) < (v.month, v.day))
        if age < MIN_SIGNUP_AGE:
            raise serializers.ValidationError(f"You must be at least {MIN_SIGNUP_AGE} years old to create an account")
        return v


def personal_details(data: dict) -> dict:
    """The personal-details fields of a validated sign-up, as stored on users / auth_signup_requests."""
    return {
        "first_name": data["first_name"],
        "last_name": data["last_name"],
        "date_of_birth": data["date_of_birth"],
        "gender": data["gender"],
        "gender_custom": data["gender_custom"] if data["gender"] == "custom" else "",
        "phone": data["phone"],
    }


class RegisterSerializer(PersonalDetailsSerializer):
    """Self-service sign-up, page 1: your details, email and password. The company comes afterwards."""

    email = EmailField()
    password = PasswordField()


class SignupSerializer(PersonalDetailsSerializer):
    """Accepting an invitation: the link's token, your details and a password (the email comes from the invitation)."""

    token = LinkTokenField()
    password = PasswordField()


class TokenSerializer(StrictSerializer):
    """A single-use link's token (email confirmation)."""

    token = LinkTokenField()


# ---- the company and its team (apps/accounts/views/company.py, team.py)

COUNTRY_CODE = r"^[A-Z]{2}$"


class CompanyNameField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(min_length=2, max_length=200, **kwargs)

    def to_internal_value(self, data):
        return one_line(super().to_internal_value(data))


def _website(**kwargs) -> serializers.RegexField:
    return serializers.RegexField(URL_PATTERN, max_length=300, required=False, allow_null=True, **kwargs)


class CompanySerializer(StrictSerializer):
    """Adding your company (sign-up page 2, or "Add company" in the app). linkedin_url: its LinkedIn company page
    (required), which becomes the company's first tracked page. target_countries / target_industries: optional start
    of the market profile (Settings -> Market), checked there."""

    name = CompanyNameField()
    linkedin_url = LinkedInCompanyUrlField()
    website = _website(default=None)
    country = serializers.RegexField(COUNTRY_CODE, required=False, default="AE")
    industry = serializers.CharField(required=False, allow_null=True, allow_blank=True, default=None, max_length=120)
    target_countries = serializers.ListField(
        child=serializers.CharField(allow_blank=True), required=False, default=list, max_length=MAX_TARGET_COUNTRIES
    )
    target_industries = serializers.ListField(
        child=serializers.CharField(allow_blank=True), required=False, default=list, max_length=MAX_TARGET_INDUSTRIES
    )


class CompanyUpdateSerializer(StrictSerializer):
    """Changing the company's details (super admin). Only the fields sent change (no defaults, so unsent fields are
    left out). default_account_id: the LinkedIn page the app opens on for everyone in the company."""

    name = CompanyNameField(required=False, allow_null=True)
    website = _website()
    country = serializers.RegexField(COUNTRY_CODE, required=False, allow_null=True)
    industry = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=120)
    default_account_id = serializers.IntegerField(required=False, allow_null=True)


class DeleteCompanySerializer(StrictSerializer):
    """Deleting the company (super admin): the current password (Microsoft-only accounts: the email) and the
    company's name."""

    password = serializers.CharField(min_length=1, max_length=320, trim_whitespace=False)
    company_name = serializers.CharField(min_length=1, max_length=200, trim_whitespace=False)


class CompanyOutSerializer(serializers.ModelSerializer):
    """A company as the app shows it. Load it with select_related("created_by", "updated_by")."""

    super_admin_id = serializers.ReadOnlyField()
    default_account_id = serializers.ReadOnlyField()
    created_at = IsoDateTimeField()
    created_by = serializers.SerializerMethodField()
    updated_at = IsoDateTimeField()
    updated_by = serializers.SerializerMethodField()

    class Meta:
        model = Company
        fields = [
            "id",
            "name",
            "slug",
            "website",
            "country",
            "industry",
            "super_admin_id",
            "default_account_id",
            "created_at",
            "created_by",
            "updated_at",
            "updated_by",
        ]

    def get_created_by(self, c: Company) -> str | None:
        return c.created_by.email if c.created_by_id else None

    def get_updated_by(self, c: Company) -> str | None:
        return c.updated_by.email if c.updated_by_id else None


class MemberSerializer(serializers.Serializer):
    """Someone in the company. context["super_admin_id"]: who is the company's super admin. Load the users with
    select_related("created_by")."""

    id = serializers.IntegerField()
    email = serializers.CharField()
    name = serializers.CharField()
    role = serializers.SerializerMethodField()
    active = serializers.BooleanField(source="is_active")
    has_password = serializers.SerializerMethodField()
    last_login_at = IsoDateTimeField(source="last_login")
    created_at = IsoDateTimeField()
    created_by = serializers.SerializerMethodField()

    def get_role(self, u: User) -> str:
        return "superadmin" if u.id == self.context["super_admin_id"] else "admin"

    def get_has_password(self, u: User) -> bool:
        return u.has_usable_password()

    def get_created_by(self, u: User) -> str | None:
        return u.created_by.email if u.created_by_id else None


class InvitationSerializer(serializers.Serializer):
    """A pending invitation (without its link: that is only shown right after creating or renewing it)."""

    id = serializers.IntegerField()
    email = serializers.CharField()
    invited_by = serializers.SerializerMethodField()
    created_at = IsoDateTimeField()
    expires_at = IsoDateTimeField()
    emailed_at = IsoDateTimeField()

    def get_invited_by(self, inv: Invitation) -> str | None:
        return inv.invited_by.email if inv.invited_by_id else None


class InviteSerializer(StrictSerializer):
    """Inviting an admin. Everyone invited joins as an admin; the super admin role is only ever handed over."""

    email = EmailField()
