"""Connect a company page to LinkedIn with tokens a page admin made in LinkedIn's developer portal (Auth tab → OAuth
2.0 tools → Create token), instead of signing in through Settings → Connect. Useful when the person running the app
isn't an admin of the page.

The tokens are typed in hidden (never on the command line, so they stay out of the shell history), checked with
LinkedIn, stored encrypted, and the page's first sync runs straight away.

    python manage.py linkedin_tokens               # asks which page
    python manage.py linkedin_tokens --account 3

Needs LINKEDIN_CLIENT_ID, LINKEDIN_CLIENT_SECRET (the same developer app that made the tokens) and TOKEN_ENCRYPTION_KEY.
"""

from getpass import getpass

from django.core.management.base import BaseCommand, CommandError

from apps.linkedin_client import oauth
from apps.linkedin_connect.services import connection as li
from common.conf import linkedin_configured
from common.constants.accounts import SHOWN_KINDS
from common.constants.linkedin import SCOPES
from common.timeutil import now_utc
from core.models import Account


def _seconds_left(info: dict) -> int | None:
    exp = info.get("expires_at")
    return int(exp - now_utc().timestamp()) if exp else None


class Command(BaseCommand):
    help = "Connect a company page to LinkedIn with an access token (and refresh token) from LinkedIn's token generator"

    def add_arguments(self, parser):
        parser.add_argument("--account", type=int, help="The page's id in the app (asked if left out)")

    def handle(self, *args, account: int | None, **options):
        if not linkedin_configured():
            raise CommandError("Set LINKEDIN_CLIENT_ID, LINKEDIN_CLIENT_SECRET and TOKEN_ENCRYPTION_KEY in server/.env first.")
        page = self._page(account)

        access = getpass("Access token (hidden): ").strip()
        if not access:
            raise CommandError("No access token given.")
        refresh = getpass("Refresh token (hidden; Enter if you have none): ").strip()

        try:
            info = oauth.introspect(access)
        except oauth.LinkedInAuthError as e:
            raise CommandError(
                f"LinkedIn couldn't check the access token: {e.message or e.code}. Is it from the same developer app as LINKEDIN_CLIENT_ID?"
            ) from e
        if not info.get("active"):
            raise CommandError(f"LinkedIn says this access token isn't active ({info.get('status', 'unknown')}). Make a new one.")
        granted = set((info.get("scope") or "").replace(",", " ").split())
        missing = [s for s in SCOPES if s not in granted]
        if missing:
            self.stdout.write(
                self.style.WARNING(
                    f"The token doesn't have {', '.join(missing)}: some data won't be readable. Make a new token with {', '.join(SCOPES)} ticked."
                )
            )
        tokens = {"access_token": access, "expires_in": _seconds_left(info)}
        if refresh:
            tokens["refresh_token"] = refresh
            try:
                tokens["refresh_token_expires_in"] = _seconds_left(oauth.introspect(refresh))
            except oauth.LinkedInAuthError:
                self.stdout.write(self.style.WARNING("LinkedIn didn't say when the refresh token ends; it's stored anyway."))

        try:
            outcome = li.connect_with_tokens(page, tokens, None)
            if outcome == "choose":
                urn = self._pick(li.status(page)["choices"])
                li.choose(page, urn, inline=True)
            else:
                li.start_sync(page, inline=True)
        except li.LinkedInError as e:
            raise CommandError(e.message) from e

        status = li.status(page)
        days = (tokens["expires_in"] or 0) // 86400
        self.stdout.write(
            f"{page.name} is linked to {Account.objects.get(id=page.id).linkedin_urn}. Access token: {days} days left"
            + (", renews itself." if refresh else "; no refresh token, so connect again before then.")
        )
        if status["sync_status"] == "ok":
            s = status["sync_summary"]
            self.stdout.write(
                self.style.SUCCESS(
                    f"Synced: {s.get('posts_created', 0)} new posts, {s.get('posts_updated', 0)} updated, "
                    f"{s.get('snapshots', 0)} snapshots, {s.get('days', 0)} days of page totals ({s.get('calls', 0)} API calls)."
                )
            )
        else:
            raise CommandError(f"Linked, but the first sync failed: {status['sync_error']}")

    def _page(self, account_id: int | None) -> Account:
        pages = Account.objects.filter(kind__in=SHOWN_KINDS).select_related("company").order_by("company__name", "id")
        if account_id is None:
            for a in pages:
                self.stdout.write(f"  {a.id:>4}  {a.name}  ({a.company.name}){'  linked' if a.linkedin_urn else ''}")
            raw = input("Which page (id)? ").strip()
            account_id = int(raw) if raw.isdigit() else -1
        page = pages.filter(id=account_id).first()
        if page is None:
            raise CommandError(f"No company page with id {account_id}.")
        return page

    def _pick(self, choices: list[dict]) -> str:
        self.stdout.write("This LinkedIn account manages several pages:")
        for i, c in enumerate(choices, start=1):
            self.stdout.write(f"  {i}  {c['name']}")
        raw = input("Which one is this page (number)? ").strip()
        if not raw.isdigit() or not 1 <= int(raw) <= len(choices):
            raise CommandError("No page chosen; nothing synced. Run the command again.")
        return choices[int(raw) - 1]["urn"]
