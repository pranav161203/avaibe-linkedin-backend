"""Give an existing company that has no super admin yet its first one: a new account, created here.

For companies that were set up before sign-up existed (for example AVAIBE, whose data was imported). New companies
get their super admin from "Create an account" instead, and a company that already has one changes it with
Transfer ownership in the app. The password is typed in the terminal and checked against the same rules as the app.

    python manage.py create_owner --company avaibe --email you@avaibe.com --name "Your Name"
"""

import getpass

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.services import AuthError
from apps.accounts.services.names import split_name
from apps.accounts.services.passwords import set_password
from core.models import Company, User


class Command(BaseCommand):
    help = "Create the first super admin (Owner) of an existing company that has none"

    def add_arguments(self, parser):
        parser.add_argument("--company", required=True, help="The company's slug (for example avaibe) or exact name")
        parser.add_argument("--email", required=True)
        parser.add_argument("--name", default="", help='"First Last": the first word is the first name, the rest the surname')
        parser.add_argument("--password", default=None, help=argparse_hidden_help())

    def handle(self, *args, company: str, email: str, name: str, password: str | None, **options):
        c = Company.objects.filter(slug=company.strip().lower()).first() or Company.objects.filter(name__iexact=company.strip()).first()
        if c is None:
            raise CommandError(f"No company called {company}. Companies: {', '.join(Company.objects.values_list('slug', flat=True))}")
        if c.super_admin_id:
            raise CommandError(f"{c.name} already has an owner ({c.super_admin.email}). They can use Transfer ownership in Settings → Team.")
        email = email.strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise CommandError(f"{email} already has an account")

        first, last = split_name(name)
        user = User(email=email, first_name=first, last_name=last, company=c)
        if password is None:
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Password (again): "):
                raise CommandError("The passwords do not match")
        try:
            set_password(user, password)  # the app's rules: length, letters and numbers, not like the email
        except AuthError as e:
            raise CommandError(e.message) from e
        with transaction.atomic():
            user.save()
            if Company.objects.filter(id=c.id, super_admin__isnull=True).update(super_admin=user) != 1:
                raise CommandError(f"{c.name} got an owner meanwhile")
        self.stdout.write(self.style.SUCCESS(f"{email} is now the owner of {c.name}. Sign in at the app."))


def argparse_hidden_help() -> str:
    return "For scripts and tests only; leave it out to be asked (so it isn't saved in your shell history)"
