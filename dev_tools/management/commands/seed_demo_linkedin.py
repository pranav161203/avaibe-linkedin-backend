"""Set up the demo company page and fill it through the (mock) LinkedIn API, exactly as a real sync would.

    python manage.py seed_demo_linkedin            # needs the backend running with MOCK_LINKEDIN=1
    python manage.py seed_demo_linkedin --reset    # wipe the demo page's data first

Creates (or refreshes) one test page, "Demo company", kept apart from real data by is_test. A new demo page joins
the company "Demo company" (made if missing); to see it in the app, sign in as someone in that company. Never run
this against the database real customers use.
"""

import json

from django.core.management.base import BaseCommand

from apps.ingestion.services.sync import API_NOTE, sync_company
from apps.linkedin_client.community_api import LinkedInAPI
from core.models import Account, AccountDoc, Company, PageAudience, PageDaily, Post
from dev_tools.mock_linkedin import MOCK_DIR
from dev_tools.mock_linkedin.server import TOKENS

MOCK_BASE = "http://127.0.0.1:8002/mock-linkedin"
PAGE_TOKEN = "mock-page-admin"
assert PAGE_TOKEN in TOKENS


class Command(BaseCommand):
    help = "Create the demo company page and sync it from the mock LinkedIn API"

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete the demo page's posts and page data first")
        parser.add_argument("--base", default=MOCK_BASE, help="API base URL (default: the local mock)")

    def handle(self, *args, **opts):
        world = json.loads((MOCK_DIR / "linkedin_world.json").read_text(encoding="utf-8"))
        org = world["organization"]

        page = Account.objects.filter(name="Demo company", kind="company").first()
        if page is None:
            company = Company.objects.filter(slug="demo").first() or Company.objects.create(name="Demo company", slug="demo")
            page = Account(name="Demo company", kind="company", company=company)
        page.is_test, page.linkedin_urn = True, org["urn"]
        page.linkedin_url = page.linkedin_url or f"https://www.linkedin.com/company/{org['vanityName']}"
        page.save()

        if opts["reset"]:
            Post.objects.filter(account=page).delete()
            PageDaily.objects.filter(account=page).delete()
            PageAudience.objects.filter(account=page).delete()
            self.stdout.write("Cleared the demo page's data")

        # The mock API's token (a real connection would keep LinkedIn's token server-side instead)
        AccountDoc.objects.update_or_create(
            account=page, kind="api_access", defaults={"data": {"token": PAGE_TOKEN, "note": "Demo token for the mock LinkedIn API"}}
        )

        r = sync_company(page, LinkedInAPI(PAGE_TOKEN, base=opts["base"]))
        self.stdout.write(
            f"{r.account}: {r.posts_created} new / {r.posts_updated} updated posts, {r.snapshots} snapshots, "
            f"{r.days} days, {r.demographic_rows} audience rows, {r.calls} API calls"
        )
        self.stdout.write(self.style.SUCCESS(f"Demo data synced through the {'mock' if 'mock' in opts['base'] else 'real'} API. ({API_NOTE})"))
