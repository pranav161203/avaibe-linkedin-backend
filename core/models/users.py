"""People who use the app. Sign-in state (sessions, tokens, invitations) lives in auth_tokens.py, not here."""

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models

from common.constants.people import GENDERS
from core.models.base import Audited


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email: str, password: str | None = None, **extra):
        if not email:
            raise ValueError("An email is required")
        user = self.model(email=email.strip().lower(), **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()  # Microsoft sign-in only
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra):
        """Not used: every person belongs to a company, so accounts start from "Create an account" in the app.
        Give someone the database screens (/admin) afterwards with `manage.py grant_staff <email>`."""
        raise ValueError("Create the account in the app (Create an account), then run: manage.py grant_staff <email>")


class User(AbstractBaseUser, Audited):
    """A person who can sign in, with email + password and/or Microsoft. A person belongs to at most one company:
    none right after "Create an account" if they skipped the company step, until they add one or accept an invitation.

    - Role: "superadmin" for the one person companies.super_admin_id points at, "admin" for everyone else in the
      company, and None without a company. It is not stored here, so there can never be two super admins or a
      mismatch (see `role`).
    - first_name / last_name: the name, stored once. `name` joins them for display.
    - date_of_birth, gender, phone: personal details from sign-up. The phone is stored in international format
      (+9715...) and is not verified; the email is (by the confirmation link).
    - password: Django's hasher field. Argon2id one-way hash with a per-user random salt (see PASSWORD_HASHERS);
      never encrypted and never readable back. Unusable ("!...") for people who only use Microsoft.
    - is_staff: platform staff who may open the raw database screens (/admin). Not a role in the app and never
      set from it: only `manage.py grant_staff`.
    - created_by / updated_by / created_at / updated_at: from Audited (created_by is who invited them, or the person
      themselves after "Create an account"). Changing someone's role updates updated_*, never created_*.
    """

    email = models.EmailField(max_length=320, unique=True)
    first_name = models.CharField(max_length=100, blank=True, default="")
    last_name = models.CharField(max_length=100, blank=True, default="")
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=20, choices=[(g, g.capitalize()) for g in GENDERS], blank=True, default="")
    gender_custom = models.CharField(max_length=50, blank=True, default="")  # when gender = "custom"
    phone = models.CharField(max_length=20, blank=True, default="")  # E.164, e.g. +971501234567
    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, null=True, blank=True, related_name="users", db_column="company_id")
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    objects = UserManager()
    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        db_table = "users"
        ordering = ["email"]

    def __str__(self) -> str:
        return self.name or self.email

    @property
    def name(self) -> str:
        """The display name, "First Last" ("" when neither is known, e.g. invited and not signed in yet)."""
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def role(self) -> str | None:
        """ "superadmin" if this person is their company's super admin, "admin" for anyone else in a company, None
        without a company."""
        if not self.company_id:
            return None
        return "superadmin" if self.company.super_admin_id == self.id else "admin"

    @property
    def is_superuser(self) -> bool:
        return self.is_staff

    def has_perm(self, perm, obj=None) -> bool:
        return self.is_staff

    def has_perms(self, perm_list, obj=None) -> bool:
        return self.is_staff

    def has_module_perms(self, app_label) -> bool:
        return self.is_staff
