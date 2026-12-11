"""CSV import. One row = one post + one snapshot. Rows for the same post_url update that post and
add/replace the snapshot for the given checkpoint. Each row is saved on its own, so one bad row
doesn't block the rest."""

import csv
import io
from datetime import date

from django.db import transaction
from django.http import HttpResponse
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.permissions import check_account
from apps.accounts.auth.throttling import throttled
from apps.ingestion.services.imports import linkedin_export
from apps.ingestion.services.imports.csv_import import TEMPLATE_COLUMNS, import_row
from common.errors import fail
from common.params import int_param
from core.models import (
    Account,
)

# Column headings that only appear in LinkedIn's page-analytics exports (content, followers, visitors)
LINKEDIN_EXPORT_HEADINGS = (
    "Post title",
    "Post link",
    "Impressions (total)",
    "Total followers",
    "Total page views (total)",
    "Total unique visitors (total)",
    "Total views",
    "Job function",
    "Company size",
)


@api_view(["GET"])
def template(request):
    example = {
        "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:0000000000000000000/",
        "published_at_local": "2026-11-10 10:30",
        "format": "carousel",
        "topic": "ERP challenges",
        "industry": "Trading",
        "keywords": "erp;inventory",
        "cta": "Comment ERP for the checklist",
        "hashtags": "#erp #uae",
        "author": "Your company",
        "caption": "",
        "checkpoint": "24h",
        "captured_at_local": "2026-11-11 10:30",
    }
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=TEMPLATE_COLUMNS)
    w.writeheader()
    w.writerow({c: example.get(c, "") for c in TEMPLATE_COLUMNS})
    resp = HttpResponse(buf.getvalue(), content_type="text/csv")
    resp["Content-Disposition"] = "attachment; filename=linkedin_posts_template.csv"
    return resp


@throttled("import")
@api_view(["POST"])
def import_linkedin_export(request):
    """One or more files exported from LinkedIn page analytics (content, followers, visitors).
    Optional exported_on (YYYY-MM-DD); otherwise read from LinkedIn's file name, else today."""
    user = request.user
    account_id = int_param(request, "account_id", required=True)
    check_account(user, account_id)
    account = Account.objects.get(id=account_id)
    uploads = request.FILES.getlist("files")
    if not uploads:
        fail(422, "Attach at least one export file")
    exported_on = None
    if request.data.get("exported_on"):
        try:
            exported_on = date.fromisoformat(str(request.data["exported_on"]))
        except ValueError:
            fail(422, "Export date must be in YYYY-MM-DD format")
    results = []
    for f in uploads:
        if f.size > 20 * 1024 * 1024:
            results.append({"file": f.name, "kind": None, "errors": ["File is larger than 20 MB"]})
            continue
        try:
            results.append(linkedin_export.import_file(account, f.name, f.read(), exported_on))
        except linkedin_export.ExportError as e:
            results.append({"file": f.name, "kind": None, "errors": [str(e)]})
    return Response({"account": account.name, "files": results})


@throttled("import")
@api_view(["POST"])
def import_csv(request):
    user = request.user
    account_id = int_param(request, "account_id", required=True)
    check_account(user, account_id)
    upload = request.FILES.get("file")
    if upload is None:
        fail(422, "Attach a CSV file")
    raw = upload.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    reader = csv.DictReader(io.StringIO(text))
    headers = set(reader.fieldnames or [])
    if not {"published_at_local", "format"} <= headers:
        # A LinkedIn export re-saved as CSV loses its sheet names: point to the original Excel file instead
        top = " ".join(text.splitlines()[:5])
        if any(m in top for m in LINKEDIN_EXPORT_HEADINGS):
            fail(
                400,
                "This looks like a LinkedIn analytics export saved as CSV. Upload the original Excel file (.xls) "
                "under “LinkedIn page export” above instead: it has the sheets the app needs to tell posts, "
                "followers and visitors apart.",
            )
    missing = {"published_at_local", "format"} - headers
    if missing:
        fail(400, f"Missing required columns: {', '.join(sorted(missing))}")

    created = updated = snapshots = 0
    errors: list[dict] = []
    for i, row in enumerate(reader, start=2):  # row 1 is the header
        row = {k: (v or "") for k, v in row.items() if k}
        try:
            with transaction.atomic():  # a failing row leaves nothing half-saved
                outcome, snap_saved = import_row(row, account_id)
        except (ValueError, KeyError) as e:
            errors.append({"row": i, "error": str(e)})
            continue
        created += outcome == "created"
        updated += outcome == "updated"
        snapshots += snap_saved
    return Response({"posts_created": created, "posts_updated": updated, "snapshots_saved": snapshots, "errors": errors})
