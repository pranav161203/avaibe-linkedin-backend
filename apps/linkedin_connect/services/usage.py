"""How many LinkedIn API calls the app makes, for Settings -> LinkedIn and for staying under LinkedIn's daily limits.

LinkedIn limits calls per developer app and per member per day (reset at midnight UTC) and doesn't report what is
left, so the app counts its own: every round of calls (a sync, or connecting a page) is a SyncRun with its calls per
endpoint. The limits apply to the whole app, so automatic syncs stop for the day after AUTO_SYNC_DAILY_CALLS calls
across all companies, or after LinkedIn has refused a call with 429.
"""

from collections import Counter
from datetime import datetime, time, timedelta, timezone

from django.db.models import Sum

from apps.linkedin_client.community_api import LinkedInAPI
from common.constants.linkedin import AUTO_SYNC_DAILY_CALLS, CONNECT, SYNC_FAILED, SYNC_OK, SYNC_RUNNING
from common.timeutil import as_utc, now_utc
from core.models import Account, SyncRun

HISTORY_DAYS = 30


def day_start(now: datetime | None = None) -> datetime:
    """Midnight UTC today: when LinkedIn's daily counts start again."""
    return datetime.combine((now or now_utc()).astimezone(timezone.utc).date(), time(0), tzinfo=timezone.utc)


def _today():
    return SyncRun.objects.filter(started_at__gte=day_start())


def calls_today() -> int:
    """Calls the whole app made today (LinkedIn's limits are per app)."""
    return _today().aggregate(n=Sum("calls"))["n"] or 0


def throttled_today() -> bool:
    return _today().filter(throttled__gt=0).exists()


def auto_sync_allowed() -> bool:
    return not throttled_today() and calls_today() < AUTO_SYNC_DAILY_CALLS


def begin(account: Account, kind: str, trigger: str) -> SyncRun:
    return SyncRun.objects.create(account=account, kind=kind, trigger=trigger, status=SYNC_RUNNING, started_at=now_utc())


def end(run: SyncRun, api: LinkedInAPI | None, error: str = "") -> None:
    if api is not None:
        run.calls, run.by_endpoint = api.calls, dict(api.by_endpoint)
        run.throttled, run.failed_calls = api.throttled, api.failed
    run.status, run.error, run.finished_at = (SYNC_FAILED if error else SYNC_OK), error[:300], now_utc()
    run.save()


def summary(company_id: int) -> dict:
    """For Settings -> LinkedIn: the app's calls today against the daily budget (LinkedIn's limits are per app, so the
    count is the whole app's: numbers only), calls per day for HISTORY_DAYS, and this company's last sync."""
    now = now_utc()
    today = day_start(now)
    since = today - timedelta(days=HISTORY_DAYS - 1)
    per_day: Counter[str] = Counter()
    for started, calls in SyncRun.objects.filter(started_at__gte=since).values_list("started_at", "calls"):
        per_day[as_utc(started).date().isoformat()] += calls
    days = [(since + timedelta(days=i)).date().isoformat() for i in range(HISTORY_DAYS)]
    last = SyncRun.objects.filter(account__company_id=company_id).exclude(kind=CONNECT).exclude(status=SYNC_RUNNING).select_related("account").first()
    return {
        "calls_today": calls_today(),
        "limit": AUTO_SYNC_DAILY_CALLS,
        "paused": not auto_sync_allowed(),
        "throttled": throttled_today(),
        "resets_at": (today + timedelta(days=1)).isoformat(),
        "days": [{"date": d, "calls": per_day.get(d, 0)} for d in days],
        "last_sync": None
        if last is None
        else {
            "at": as_utc(last.started_at).isoformat(),
            "page": last.account.name,
            "calls": last.calls,
            "ok": last.status == SYNC_OK,
            "error": last.error,
        },
    }
