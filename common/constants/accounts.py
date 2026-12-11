"""LinkedIn pages (accounts) and competitors."""

ACCOUNT_KINDS = {"company": "Company page", "founder": "Founder profile", "personal": "Personal profile"}

# The app works with company pages only. Founder and personal profiles already in the database are kept but hidden
# everywhere (they never reach the screens, analytics or publishing queue), so they can come back later.
SHOWN_KINDS = ("company",)

# The market a competitor is in (Brand → Competitors)
COMPETITOR_SEGMENTS = ["software", "erp", "edtech", "it_services", "agency", "other"]
