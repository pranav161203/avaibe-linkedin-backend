"""Give (or take back) access to the raw database screens at /admin.

This is platform upkeep for the people who run the service (for example pausing a company), not a role in the app:
it never shows another company's data inside the app. The person must already have an account (Create an account).

    python manage.py grant_staff someone@company.com
    python manage.py grant_staff someone@company.com --revoke
"""

from django.core.management.base import BaseCommand, CommandError

from core.models import User


class Command(BaseCommand):
    help = "Give an existing account access to the database screens (/admin), or take it back with --revoke"

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("--revoke", action="store_true", help="Take the access back")

    def handle(self, *args, email: str, revoke: bool, **options):
        user = User.objects.filter(email__iexact=email.strip()).first()
        if user is None:
            raise CommandError(f"No account with the email {email}. Create it in the app first (Create an account).")
        user.is_staff = not revoke
        user.save(update_fields=["is_staff", "updated_at"])
        self.stdout.write(self.style.SUCCESS(f"{user.email}: database screens {'removed' if revoke else 'granted'}"))
