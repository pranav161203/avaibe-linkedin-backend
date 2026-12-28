"""AI usage for Settings → AI and the "left today" counts under the AI buttons.

Two limits apply, and whichever runs out first stops a run:
- the app's own limits per page and feature (rolling 24 hours), against accidental repeated spending;
- the AI service's daily allowance for the whole site (llm.daily_requests(): about 50 a day on a free OpenRouter
  model), which resets at midnight UTC. The service doesn't report what's left, so the app counts its own runs.
"""

from collections import Counter
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from apps.ai import llm
from apps.ai.services.chat import POST_CHAT_DAILY_LIMIT
from apps.ai.services.ideas import DAILY_RUN_LIMIT
from apps.ai.services.post_assist import POST_ASSIST_DAILY_LIMIT
from apps.ai.services.trends import DAILY_LIMIT as TRENDS_DAILY_LIMIT
from common.timeutil import now_utc, to_local
from core.models import AIRun

# The features with a daily limit per page, by AIRun kind (Compare counts as an analysis)
FEATURE_LIMITS = {"post_chat": POST_CHAT_DAILY_LIMIT, "post_assist": POST_ASSIST_DAILY_LIMIT, "ideas": DAILY_RUN_LIMIT, "trends": TRENDS_DAILY_LIMIT}
DAYS_SHOWN = 30


def _utc_midnight() -> datetime:
    return datetime.combine(now_utc().date(), time(0), tzinfo=UTC)


def service_today() -> dict:
    """The AI service's daily allowance for the whole site: {limit, used, left, resets_at}; limit and left are None
    when the service has no daily limit. Every run started today counts, failed ones too (the service saw them)."""
    limit = llm.daily_requests()
    start = _utc_midnight()
    used = AIRun.objects.filter(created_at__gte=start).count()
    return {
        "limit": limit,
        "used": used,
        "left": max(0, limit - used) if limit else None,
        "resets_at": (start + timedelta(days=1)).isoformat(),
    }


def service_left() -> int | None:
    """AI requests the service still allows the site today (None: no daily limit)."""
    return service_today()["left"]


def page_today(account_id: int) -> list[dict]:
    """Each feature's runs for one page in the last 24 hours against its limit: [{kind, used, limit}]."""
    since = now_utc() - timedelta(days=1)
    counts = Counter(
        AIRun.objects.filter(account_id=account_id, status="ok", created_at__gte=since, kind__in=FEATURE_LIMITS).values_list("kind", flat=True)
    )
    return [{"kind": k, "used": counts[k], "limit": limit} for k, limit in FEATURE_LIMITS.items()]


def usage_summary(company_id: int) -> dict:
    """One company's AI usage: this month in total and by feature, runs per day for the last 30 days, the last run."""
    start = to_local(now_utc()).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    company_runs = AIRun.objects.filter(account__company_id=company_id, status__in=["ok", "error"])
    month = list(company_runs.filter(created_at__gte=start).only("kind", "status", "input_tokens", "output_tokens", "cost_usd"))
    ok = [r for r in month if r.status == "ok"]

    by_kind: dict[str, dict] = {}
    for r in month:
        row = by_kind.setdefault(r.kind, {"kind": r.kind, "runs": 0, "failed": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": Decimal(0)})
        row["runs"] += 1
        if r.status == "ok":
            row["input_tokens"] += r.input_tokens
            row["output_tokens"] += r.output_tokens
            row["cost_usd"] += r.cost_usd
        else:
            row["failed"] += 1

    today = to_local(now_utc()).date()
    first = today - timedelta(days=DAYS_SHOWN - 1)
    since = datetime.combine(first, time(0), tzinfo=to_local(now_utc()).tzinfo)
    per_day: Counter = Counter()
    failed_per_day: Counter = Counter()
    for status, at in company_runs.filter(created_at__gte=since).values_list("status", "created_at"):
        day = to_local(at).date()
        per_day[day] += 1
        if status == "error":
            failed_per_day[day] += 1

    last = company_runs.select_related("account").order_by("-created_at").first()
    return {
        "month_start_local": start.strftime("%Y-%m-%d"),
        "runs": len(month),
        "failed_runs": len(month) - len(ok),
        "input_tokens": sum(r.input_tokens for r in ok),
        "output_tokens": sum(r.output_tokens for r in ok),
        "estimated_cost_usd": float(round(sum((r.cost_usd for r in ok), Decimal(0)), 4)),
        "by_feature": sorted(({**row, "cost_usd": float(round(row["cost_usd"], 4))} for row in by_kind.values()), key=lambda row: -row["runs"]),
        "days": [{"date": (d := first + timedelta(days=i)).isoformat(), "runs": per_day[d], "failed": failed_per_day[d]} for i in range(DAYS_SHOWN)],
        "last_run": {
            "kind": last.kind,
            "at": last.created_at.isoformat(),
            "ok": last.status == "ok",
            "error": (last.error or "")[:200],
            "page": last.account.name,
        }
        if last
        else None,
    }
