"""AI runs (ideas, trends, Analyse, Chat, Compare) finish in a thread of this server process.

A free model can take several minutes to write them, longer than the web server lets one request run (gunicorn
--timeout 60). So the request only claims the run (status "running") and returns; the thread does the work and saves
the result or the error on the same AIRun. The page asks again every few seconds while a run is "running" (ideas and
trends through their own GET, the others through GET /ai/runs/<id>).

A run whose thread died with the server stays "running" until RUNNING_STALE, after which it is ignored.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.db import close_old_connections

from apps.workspace.services import market
from common.exceptions import AIError
from common.timeutil import now_utc
from core.models import AIRun

log = logging.getLogger("ai")

RUNNING_STALE = timedelta(minutes=10)  # a "running" row older than this was left by a crash and is ignored
ERROR_SHOWN_FOR = timedelta(hours=6)  # how long the page shows that the last run failed


@dataclass
class Done:
    result: dict
    input_tokens: int
    output_tokens: int
    cost: Decimal


def launch(run: AIRun, work: Callable[[AIRun], Done]) -> None:
    """Finish `run` in a thread (tests replace this with finish)."""
    threading.Thread(target=_in_thread, args=(run.id, work), daemon=True, name=f"ai-{run.kind}-{run.id}").start()


def _in_thread(run_id: int, work: Callable[[AIRun], Done]) -> None:
    try:
        run = AIRun.objects.select_related("account").get(id=run_id)
        market.use_company(run.account.company_id)  # the thread starts without the request's company
        finish(run, work)
    finally:
        market.use_company(None)
        close_old_connections()


def finish(run: AIRun, work: Callable[[AIRun], Done]) -> None:
    try:
        done = work(run)
    except AIError as e:
        run.status, run.error = "error", str(e)
        run.save(update_fields=["status", "error"])
        return
    except Exception:
        log.exception("AI run %s failed", run.id)
        run.status, run.error = "error", "Something went wrong. Try again."
        run.save(update_fields=["status", "error"])
        return
    run.status = "ok"
    run.result = done.result
    run.input_tokens, run.output_tokens, run.cost_usd = done.input_tokens, done.output_tokens, done.cost
    run.save()


def running(account_id: int, kind: str) -> AIRun | None:
    """A run of this kind in progress for the account (ignoring ones left behind by a crash)."""
    return AIRun.objects.filter(account_id=account_id, kind=kind, status="running", created_at__gte=now_utc() - RUNNING_STALE).first()


def last_error(account_id: int, kind: str) -> str | None:
    """Why the most recent run failed, if it did, recently, and nothing has finished since."""
    last = (
        AIRun.objects.filter(account_id=account_id, kind=kind, created_at__gte=now_utc() - ERROR_SHOWN_FOR)
        .exclude(status="running")
        .only("status", "error")
        .first()
    )
    return last.error if last and last.status == "error" else None
