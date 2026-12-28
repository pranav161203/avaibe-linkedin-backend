"""Connecting a company page to LinkedIn's Community Management API, keeping its tokens fresh, and syncing its data.

1. The owner starts: start() returns LinkedIn's sign-in address; the attempt is kept in AuthFlow for CONNECT_TTL.
2. LinkedIn sends the browser back: finish() swaps the code for tokens (stored encrypted) and finds the pages the
   LinkedIn member may read. The page is linked straight away when it is clear which one it is; otherwise the owner
   picks one (choose()).
3. Syncing (apps.ingestion.services.sync) runs in a background thread: after connecting, from "Sync now", and when
   someone opens the app and the last attempt is older than SYNC_EVERY. The hosting plan has no scheduler, and the
   server sleeps when nobody uses it, so syncing follows use.

Tokens are never logged or sent to the browser. Access tokens live 60 days; the refresh token renews them.
"""

import logging
import secrets
import threading
from datetime import datetime, timedelta

from django.db import close_old_connections, transaction

from apps.ingestion.services.sync import sync_company
from apps.linkedin_client import oauth
from apps.linkedin_client.community_api import LinkedInAPI, LinkedInAPIError
from apps.linkedin_connect.services import usage as linkedin_usage
from common.conf import LINKEDIN_API_VERSION, linkedin_configured
from common.constants.linkedin import (
    AUTO,
    CONNECT,
    CONNECT_TTL,
    FULL,
    MANUAL,
    MANUAL_SYNC_EVERY,
    POST_SCOPE,
    QUICK,
    READ_ROLES,
    REFRESH_BEFORE,
    SYNC_EVERY,
    SYNC_FAILED,
    SYNC_OK,
    SYNC_RUNNING,
    SYNC_STALE,
    VERSION_RETIRED_STATUS,
)
from common.crypto import TokenKeyError, decrypt, encrypt
from common.timeutil import as_utc, now_utc
from core.models import Account, AuthFlow, PageConnection

log = logging.getLogger(__name__)

ORG_PREFIX = "urn:li:organization:"

# LinkedIn retired the API version the app sends (docs/linkedin-api-versions.md)
VERSION_RETIRED = "LinkedIn no longer accepts the API version this app uses. The app needs an update; until then it can't reach LinkedIn."


def version_retired(e: LinkedInAPIError) -> bool:
    """True when LinkedIn refused the call because the app's API version is retired; logged loudly for the team."""
    if e.status != VERSION_RETIRED_STATUS:
        return False
    log.error("LinkedIn refused API version %s (426): move to a newer version (docs/linkedin-api-versions.md)", LINKEDIN_API_VERSION)
    return True


class LinkedInError(Exception):
    """A connection or sync problem with a stable `code` for the screen and a plain `message`."""

    def __init__(self, code: str, message: str, status: int = 400):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


# ------------------------------------------------------------------ connecting


def _require_configured() -> None:
    if not linkedin_configured():
        raise LinkedInError("not_configured", "The LinkedIn connection is not set up on the server yet.", 503)


def start(user_id: int, account: Account) -> str:
    """LinkedIn's sign-in address for connecting `account`."""
    _require_configured()
    AuthFlow.objects.filter(created_at__lt=now_utc() - CONNECT_TTL).delete()
    state = secrets.token_urlsafe(32)
    AuthFlow.objects.create(state=state, flow={"kind": "linkedin", "account_id": account.id, "user_id": user_id}, created_at=now_utc())
    return oauth.authorize_url(state)


def _expiry(seconds) -> datetime | None:
    return now_utc() + timedelta(seconds=int(seconds)) if seconds else None


def _store_tokens(conn: PageConnection, tokens: dict) -> None:
    conn.access_token_enc = encrypt(tokens["access_token"])
    conn.expires_at = _expiry(tokens.get("expires_in")) or now_utc() + timedelta(days=60)
    if tokens.get("scope"):
        conn.scopes = " ".join(tokens["scope"].replace(",", " ").split())[:300]
    if tokens.get("refresh_token"):
        conn.refresh_token_enc = encrypt(tokens["refresh_token"])
        conn.refresh_expires_at = _expiry(tokens.get("refresh_token_expires_in"))


def readable_pages(api: LinkedInAPI) -> list[dict]:
    """The company pages the signed-in LinkedIn member may read statistics for: [{"urn", "name"}]."""
    acls = api.all_pages("/rest/organizationAcls", "q=roleAssignee&state=APPROVED")
    urns = list(dict.fromkeys(a.get("organization") or a.get("organizationalTarget") or "" for a in acls if a.get("role") in READ_ROLES))
    urns = [u for u in urns if u.startswith(ORG_PREFIX)]
    names: dict[str, str] = {}
    ids = [u.removeprefix(ORG_PREFIX) for u in urns]
    for i in range(0, len(ids), 50):
        body = api.get("/rest/organizationsLookup", "ids=List(" + ",".join(ids[i : i + 50]) + ")")
        names.update({k: v.get("localizedName", "") for k, v in body.get("results", {}).items()})
    return [{"urn": u, "name": names.get(u.removeprefix(ORG_PREFIX)) or u} for u in urns]


def finish(params: dict) -> tuple[int, str]:
    """LinkedIn sent the browser back with `params`. Returns (account id, "connected" | "choose").
    LinkedInError otherwise; its message is safe to show."""
    _require_configured()
    row = AuthFlow.objects.filter(state=params.get("state", "")).first()
    if row is None or row.flow.get("kind") != "linkedin" or as_utc(row.created_at) < now_utc() - CONNECT_TTL:
        raise LinkedInError("expired", "Connecting took too long. Try again.")
    flow = row.flow
    row.delete()  # single use
    account = Account.objects.filter(id=flow["account_id"]).first()
    if account is None:
        raise LinkedInError("expired", "This page no longer exists.")
    if params.get("error"):
        if params["error"] in ("user_cancelled_login", "user_cancelled_authorize"):
            raise LinkedInError("cancelled", "Connecting was cancelled.")
        raise LinkedInError("linkedin", f"LinkedIn: {params.get('error_description') or params['error']}"[:300])

    try:
        tokens = oauth.exchange_code(params.get("code", ""))
    except oauth.LinkedInAuthError as e:
        raise LinkedInError("linkedin", f"LinkedIn refused the connection: {e.message or e.code}"[:300]) from e
    outcome = connect_with_tokens(account, tokens, flow.get("user_id"))
    if outcome == "connected":
        start_sync(account)
    return account.id, outcome


def connect_with_tokens(account: Account, tokens: dict, user_id: int | None) -> str:
    """Store LinkedIn's tokens for `account` and link it to the member's page. "connected", or "choose" when the member
    manages several pages and none is linked yet. Used by the sign-in above and by `manage.py linkedin_tokens`
    (tokens a page admin made with LinkedIn's token generator). Doesn't sync."""
    api = LinkedInAPI(tokens["access_token"])
    run = linkedin_usage.begin(account, CONNECT, CONNECT)
    try:
        pages = readable_pages(api)
    except LinkedInAPIError as e:
        linkedin_usage.end(run, api, f"LinkedIn API {e.status}")
        if version_retired(e):
            raise LinkedInError("linkedin", VERSION_RETIRED) from e
        raise LinkedInError("linkedin", f"LinkedIn didn't list the pages you manage ({e.status}).") from e
    finally:
        api.close()
    if run.status == SYNC_RUNNING:
        linkedin_usage.end(run, api)
    if not pages:
        raise LinkedInError(
            "no_pages", "This LinkedIn account doesn't manage any company page. Sign in to LinkedIn as an admin of the page and try again."
        )
    if account.linkedin_urn and account.linkedin_urn not in {p["urn"] for p in pages}:
        raise LinkedInError(
            "not_admin",
            f"This LinkedIn account isn't an admin of {account.name}'s LinkedIn page. Sign in to LinkedIn as one of its admins and try again.",
        )

    conn = PageConnection.objects.filter(account=account).first() or PageConnection(account=account)
    _store_tokens(conn, tokens)
    conn.connected_by_id = user_id
    conn.connected_at = now_utc()
    conn.sync_error = ""
    chosen = account.linkedin_urn or (pages[0]["urn"] if len(pages) == 1 else None)
    conn.page_choices = [] if chosen else pages
    conn.save()
    if not chosen:
        return "choose"
    _link(account, chosen)
    return "connected"


def _link(account: Account, urn: str) -> None:
    taken = Account.objects.filter(company_id=account.company_id, linkedin_urn=urn).exclude(id=account.id).first()
    if taken:
        raise LinkedInError("taken", f"That LinkedIn page is already linked to {taken.name}.")
    if account.linkedin_urn != urn:
        account.linkedin_urn = urn
        account.save(update_fields=["linkedin_urn"])


def choose(account: Account, urn: str, inline: bool = False) -> None:
    """The owner picked which of the member's pages is this account's."""
    conn = PageConnection.objects.filter(account=account).first()
    if conn is None or not conn.page_choices:
        raise LinkedInError("not_connected", "Connect the page to LinkedIn first.")
    if urn not in {p["urn"] for p in conn.page_choices}:
        raise LinkedInError("not_admin", "Choose one of the pages listed.")
    _link(account, urn)
    conn.page_choices = []
    conn.save(update_fields=["page_choices"])
    start_sync(account, inline=inline)


def disconnect(account: Account) -> None:
    """Forget the tokens. The data already synced stays."""
    PageConnection.objects.filter(account=account).delete()


def status(account: Account) -> dict:
    conn = PageConnection.objects.filter(account=account).first()
    if conn is None:
        return {"connected": False, "configured": linkedin_configured()}
    now = now_utc()
    renewable = bool(conn.refresh_token_enc) and (conn.refresh_expires_at is None or as_utc(conn.refresh_expires_at) > now)
    # The day the connection stops working unless someone connects again
    ends = as_utc(conn.refresh_expires_at) if renewable and conn.refresh_expires_at else as_utc(conn.expires_at)
    running = conn.sync_status == SYNC_RUNNING and conn.sync_started_at and as_utc(conn.sync_started_at) > now - SYNC_STALE
    stopped = conn.sync_status == SYNC_RUNNING and not running  # the server restarted during the sync
    return {
        "connected": True,
        "configured": linkedin_configured(),
        "page_urn": account.linkedin_urn,
        "choices": conn.page_choices,
        "connected_at": as_utc(conn.connected_at).isoformat(),
        "ends_at": None if renewable and conn.refresh_expires_at is None else ends.isoformat(),
        "days_left": None if renewable and conn.refresh_expires_at is None else max(0, (ends - now).days),
        "sync_status": SYNC_FAILED if stopped else conn.sync_status,
        "last_synced_at": as_utc(conn.last_synced_at).isoformat() if conn.last_synced_at else None,
        "sync_error": "The last sync was interrupted. Try again." if stopped else conn.sync_error,
        "sync_summary": conn.sync_summary,
        # Post now needs LinkedIn's posting permission, given when the page is connected (again)
        "can_post": POST_SCOPE in conn.scopes.split(),
    }


# ------------------------------------------------------------------ tokens


def api_for(conn: PageConnection) -> LinkedInAPI:
    """An API client with a valid access token, renewing it first when it is close to expiry."""
    now = now_utc()
    try:
        if as_utc(conn.expires_at) - now < REFRESH_BEFORE and conn.refresh_token_enc:
            try:
                tokens = oauth.refresh(decrypt(conn.refresh_token_enc))
            except oauth.LinkedInAuthError as e:
                if as_utc(conn.expires_at) <= now:
                    raise LinkedInError("reconnect", "The LinkedIn connection has expired. Connect the page again.") from e
                log.warning("LinkedIn token refresh failed for account %s: %s", conn.account_id, e.code)
            else:
                _store_tokens(conn, tokens)
                conn.save(update_fields=["access_token_enc", "expires_at", "refresh_token_enc", "refresh_expires_at", "scopes"])
        if as_utc(conn.expires_at) <= now:
            raise LinkedInError("reconnect", "The LinkedIn connection has expired. Connect the page again.")
        return LinkedInAPI(decrypt(conn.access_token_enc))
    except TokenKeyError as e:
        raise LinkedInError("reconnect", "The stored LinkedIn connection can't be read. Connect the page again.") from e


# ------------------------------------------------------------------ syncing


def start_sync(account: Account, only_if_due: bool = False, inline: bool = False) -> bool:
    """Start a background sync of `account` (inline: run it now, in this process). False when one is running, or
    (only_if_due: an automatic sync) the last attempt is recent or the day's calls are used up.
    After LinkedIn has refused a call today (429), no sync runs until its limits reset at midnight UTC."""
    now = now_utc()
    if linkedin_usage.throttled_today():
        if only_if_due:
            return False
        raise LinkedInError("limit", "LinkedIn's daily limit was reached today. Syncing starts again after midnight UTC.", 429)
    if only_if_due and not linkedin_usage.auto_sync_allowed():
        return False
    with transaction.atomic():
        conn = PageConnection.objects.select_for_update().filter(account=account).first()
        if conn is None or conn.page_choices or not account.linkedin_urn:
            if only_if_due:
                return False
            raise LinkedInError("not_connected", "Connect the page to LinkedIn first.")
        started = as_utc(conn.sync_started_at) if conn.sync_started_at else None
        if conn.sync_status == SYNC_RUNNING and started and started > now - SYNC_STALE:
            return False
        if only_if_due and started and started > now - SYNC_EVERY:
            return False
        conn.sync_status, conn.sync_started_at, conn.sync_error = SYNC_RUNNING, now, ""
        conn.save(update_fields=["sync_status", "sync_started_at", "sync_error"])
    trigger = AUTO if only_if_due else MANUAL
    if inline:
        run_sync(conn.id, trigger)
    else:
        transaction.on_commit(lambda: launch(conn.id, trigger))
    return True


def start_manual_sync(account: Account) -> bool:
    """Sync now, because someone pressed Sync: at most once per MANUAL_SYNC_EVERY per page, counting automatic syncs
    too, so the button can't use up the day's LinkedIn calls. A failed last sync can be retried at once."""
    conn = PageConnection.objects.filter(account=account).only("sync_status", "sync_started_at").first()
    if conn and conn.sync_started_at and conn.sync_status != SYNC_FAILED:
        wait = as_utc(conn.sync_started_at) + MANUAL_SYNC_EVERY - now_utc()
        if wait.total_seconds() > 0:
            minutes = int(wait.total_seconds() // 60) + 1
            raise LinkedInError("too_soon", f"This page was synced less than an hour ago. You can sync it again in {minutes} minutes.", 429)
    return start_sync(account)


def launch(conn_id: int, trigger: str) -> None:
    """Runs the sync in a thread of this server process (tests replace it with run_sync)."""
    threading.Thread(target=_in_thread, args=(conn_id, trigger), daemon=True, name=f"linkedin-sync-{conn_id}").start()


def _in_thread(conn_id: int, trigger: str) -> None:
    try:
        run_sync(conn_id, trigger)
    finally:
        close_old_connections()


def _failure(e: LinkedInAPIError) -> str:
    if version_retired(e):
        return VERSION_RETIRED
    if e.status == 401:
        return "LinkedIn no longer accepts the connection. Connect the page again."
    if e.status == 403:
        return "LinkedIn refused access to this page's data. The person who connected it must be one of its admins."
    if e.status == 429:
        return "LinkedIn's daily limit is reached. The app tries again later."
    return f"LinkedIn answered with an error ({e.status}). The app tries again later."


def _full_due(conn: PageConnection) -> bool:
    """The first sync of each UTC day is a full one."""
    return conn.last_full_sync_at is None or as_utc(conn.last_full_sync_at) < linkedin_usage.day_start()


def run_sync(conn_id: int, trigger: str = MANUAL) -> None:
    conn = PageConnection.objects.select_related("account").filter(id=conn_id).first()
    if conn is None:
        return
    full = _full_due(conn)
    run = linkedin_usage.begin(conn.account, FULL if full else QUICK, trigger)
    api = None
    try:
        api = api_for(conn)
        res = sync_company(conn.account, api, full=full)
        conn.sync_status, conn.last_synced_at, conn.sync_error = SYNC_OK, now_utc(), ""
        if full:
            conn.last_full_sync_at = conn.last_synced_at
        conn.sync_summary = {
            "kind": run.kind,
            "posts_created": res.posts_created,
            "posts_updated": res.posts_updated,
            "posts_deleted": res.posts_deleted,
            "snapshots": res.snapshots,
            "days": res.days,
            "calls": res.calls,
        }
    except LinkedInError as e:
        conn.sync_status, conn.sync_error = SYNC_FAILED, e.message
    except LinkedInAPIError as e:
        log.warning("LinkedIn sync of account %s: API %s", conn.account_id, e.status)
        conn.sync_status, conn.sync_error = SYNC_FAILED, _failure(e)
    except Exception:
        log.exception("LinkedIn sync of account %s failed", conn.account_id)
        conn.sync_status, conn.sync_error = SYNC_FAILED, "The sync stopped because of an error. Try again later."
    finally:
        if api is not None:
            api.close()
    linkedin_usage.end(run, api, conn.sync_error if conn.sync_status == SYNC_FAILED else "")
    conn.save(update_fields=["sync_status", "last_synced_at", "sync_error", "sync_summary", "last_full_sync_at"])


__all__ = [
    "LinkedInError",
    "choose",
    "connect_with_tokens",
    "disconnect",
    "finish",
    "launch",
    "readable_pages",
    "run_sync",
    "start",
    "start_sync",
    "status",
]
