"""Leads and the sales pipeline."""

# Where a lead came from
LEAD_SOURCES = {
    "company_post": "Company page post",
    "founder_post": "Founder's post",
    "company_page": "Company page (visit / message)",
    "founder_profile": "Founder's profile / message",
    "website": "Website",
    "referral": "Referral",
    "event": "Event",
    "other": "Other",
}

# Sources for founder profiles, which the app no longer shows. Older leads keep theirs; new leads can't use them.
FOUNDER_SOURCES = {"founder_post", "founder_profile"}

# Pipeline stages, in order
LEAD_STAGES = {"new": "New", "talking": "In talks", "proposal": "Proposal sent", "won": "Won", "lost": "Lost"}
