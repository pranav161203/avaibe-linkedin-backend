"""Leads API."""

from django.test import TestCase
from rest_framework.test import APIClient

from tests.factories import as_owner, make_account


class LeadsApiTests(TestCase):
    """Leads log / pipeline: business facts only, closing date follows the stage."""

    def test_create_move_and_reject_personal_fields(self):
        acc = make_account(name="Co", kind="company")
        client = APIClient()
        body = {
            "account_id": acc.id,
            "received_on": "2026-11-10",
            "source": "company_post",
            "company": "Example School",
            "in_target_market": True,
            "role": "Principal",
            "decision_maker": True,
            "service": "LMS",
            "value": 40000,
        }
        with as_owner():
            r = client.post("/api/v1/leads", body, format="json")
            self.assertEqual(r.status_code, 201, r.content)
            lead = r.json()
            self.assertEqual((lead["stage"], lead["closed_on"]), ("new", None))
            # Won: a closing date is set; reopened: it's cleared
            r = client.put(f"/api/v1/leads/{lead['id']}", {**body, "stage": "won"}, format="json")
            self.assertIsNotNone(r.json()["closed_on"])
            r = client.put(f"/api/v1/leads/{lead['id']}", {**body, "stage": "talking", "closed_on": "2026-11-12"}, format="json")
            self.assertIsNone(r.json()["closed_on"])
            # No personal details: unknown fields such as a name or email are refused
            r = client.post("/api/v1/leads", {**body, "contact_email": "someone@example.com"}, format="json")
            self.assertEqual(r.status_code, 422)
            self.assertEqual(len(client.get("/api/v1/leads", {"account_id": acc.id}).json()), 1)
            # Qualified by default = UAE-based decision-maker; the team can override it
            self.assertTrue(lead["is_qualified"])
            r = client.put(f"/api/v1/leads/{lead['id']}", {**body, "qualified": False}, format="json")
            self.assertEqual((r.json()["qualified"], r.json()["is_qualified"]), (False, False))
            r = client.put(f"/api/v1/leads/{lead['id']}", {**body, "in_target_market": None}, format="json")
            self.assertIsNone(r.json()["is_qualified"])  # unknown until UAE is known
            # First reply: recorded once, not moved by a second click
            first = client.post(f"/api/v1/leads/{lead['id']}/replied").json()["replied_at"]
            self.assertIsNotNone(first)
            self.assertEqual(client.post(f"/api/v1/leads/{lead['id']}/replied").json()["replied_at"], first)

    def test_founder_sources_only_stay_on_older_leads(self):
        from core.models import Lead

        acc = make_account(name="Co", kind="company")
        client = APIClient()
        body = {"account_id": acc.id, "received_on": "2026-11-10", "source": "founder_post", "company": "Example School"}
        with as_owner():
            self.assertEqual(client.post("/api/v1/leads", body, format="json").status_code, 422)  # profiles are hidden
            old = Lead.objects.create(account=acc, received_on="2026-01-01", source="founder_post", company="Old")
            r = client.put(f"/api/v1/leads/{old.id}", {**body, "company": "Old, renamed"}, format="json")
            self.assertEqual((r.status_code, r.json()["source"]), (200, "founder_post"))  # an older lead keeps its source
