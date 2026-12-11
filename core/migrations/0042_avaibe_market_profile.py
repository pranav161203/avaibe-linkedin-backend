"""AVAIBE's market profile keeps what the code assumed for it, now that the code assumes nothing:
- its post topics move from the code (apps/content/services/topics.py) into the profile, with exactly the keywords and rules
  the code used, so its imports are tagged as before;
- its target industry is Education, which every company used to count by default (Settings -> Audience definitions);
- India's holidays stay on its calendar ("Also show holidays for"), as the calendar always showed them.
Only the company with the slug "avaibe" changes; its other market settings stay empty (automatic: the UAE)."""

from django.db import migrations

TOPICS = [
    {"name": "AVAIBE Tech Debate", "keywords": ["tech debate", "showdown", "tech war", "\\bvs\\.?\\b", "🆚", "head to head", "which one (would you|comes out)"], "industry": "", "rule": "opening", "covers": []},
    {"name": "Cybersecurity", "keywords": ["cyber", "phishing", "deepfake", "shadow ai", "vulnerabilit", "\\battack", "security gap", "intrusion", "fraud", "sensitive (student )?data"], "industry": "", "rule": "", "covers": []},
    {"name": "Commodity trading", "keywords": ["commodit", "trading desk", "\\btraders?\\b", "\\blng\\b", "\\bdmcc\\b", "\\bmetals\\b", "trading firms?"], "industry": "Commodity trading", "rule": "", "covers": []},
    {"name": "Education & LMS", "keywords": ["\\bschools?\\b", "\\blms\\b", "\\bstudents?\\b", "classroom", "teachers?", "educators?", "\\bspea\\b", "children", "higher education", "curriculum", "learning outcomes"], "industry": "Education", "rule": "", "covers": []},
    {"name": "ERP & CRM", "keywords": ["\\berp\\b", "\\bcrm\\b", "enquir", "follow-?ups?", "spreadsheet", "inventory", "customer (records|details|relationships)", "e-invoicing", "corporate tax"], "industry": "", "rule": "", "covers": []},
    {"name": "Websites & digital marketing", "keywords": ["website", "\\bseo\\b", "\\bbrand\\b", "digital marketing", "digital presence", "\\bvisitors?\\b", "\\bads\\b"], "industry": "", "rule": "", "covers": []},
    {"name": "Mobile apps", "keywords": ["mobile app", "\\bapp idea", "\\bapps?\\b.*built your way"], "industry": "", "rule": "", "covers": []},
    {"name": "UAE trade & economy", "keywords": ["hormuz", "\\bports?\\b", "logistics", "etihad rail", "trade corridors?", "customs", "competition forum", "\\beconomy\\b"], "industry": "", "rule": "", "covers": []},
    {"name": "UAE AI & innovation", "keywords": ["\\buae\\b", "dubai", "sharjah", "abu dhabi", "emirati", "arabic", "falcon", "\\btii\\b", "saudi"], "industry": "", "rule": "", "covers": []},
    {"name": "AI infrastructure & compute", "keywords": ["data[- ]cent", "\\bcompute\\b", "\\bgpus?\\b", "power grid", "electricity", "\\btpus?\\b", "h100", "infrastructure"], "industry": "", "rule": "", "covers": []},
    {"name": "AI models & tools", "keywords": ["\\bgpt", "chatgpt", "claude", "gemini", "grok", "qwen", "\\bmeta\\b", "\\bmuse\\b", "genie", "\\bsiri\\b", "openai", "deepmind", "\\bmodels?\\b", "altman", "image generation", "generative", "\\bastra\\b", "\\bfable\\b"], "industry": "", "rule": "", "covers": []},
    {"name": "AI for business", "keywords": ["business(es)?", "productivity", "workflows?", "work smarter", "future of work", "automat", "decisions?"], "industry": "", "rule": "", "covers": []},
    {"name": "AVAIBE services & brand", "keywords": ["at avaibe,? we", "avaibe (helps|builds|works|is your)", "partner", "we build", "co-?founder", "coming soon", "stay tuned", "behind the scenes", "contact us", "digital solutions?", "vision"], "industry": "", "rule": "", "covers": ["ERP & CRM", "Education & LMS", "Mobile apps", "Websites & digital marketing"]},
    {"name": "AI trends (general)", "keywords": ["\\bai\\b|artificial intelligence"], "industry": "", "rule": "fallback", "covers": []},
]


def forward(apps, schema_editor):
    Company = apps.get_model("core", "Company")
    CompanySetting = apps.get_model("core", "CompanySetting")
    company = Company.objects.filter(slug="avaibe").first()
    if company is None:
        return
    row, _ = CompanySetting.objects.get_or_create(company=company, section="market", defaults={"value": {}})
    value = dict(row.value or {})
    value.setdefault("topics", TOPICS)
    value.setdefault("target_industries", ["education"])
    value.setdefault("holiday_countries", ["IN"])
    row.value = value
    row.save(update_fields=["value"])


def backward(apps, schema_editor):
    CompanySetting = apps.get_model("core", "CompanySetting")
    for row in CompanySetting.objects.filter(company__slug="avaibe", section="market"):
        row.value = {k: v for k, v in (row.value or {}).items() if k not in ("topics", "target_industries", "holiday_countries")}
        row.save(update_fields=["value"])


class Migration(migrations.Migration):
    dependencies = [("core", "0041_lead_fields_for_any_market")]
    operations = [migrations.RunPython(forward, backward)]
