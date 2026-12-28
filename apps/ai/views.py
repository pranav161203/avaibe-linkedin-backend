"""Claude endpoints: generate and read strategy ideas, turn a post idea into a draft."""

import json

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.auth.permissions import check_account, for_viewer
from apps.accounts.auth.throttling import throttled
from apps.ai import llm
from apps.ai.serializers import (
    AIRunSerializer,
    ComparePostsSerializer,
    GenerateSerializer,
    PostAssistSerializer,
    PostChatSerializer,
    TrendsSerializer,
)
from apps.ai.services import background
from apps.ai.services import chat as ai_chat
from apps.ai.services import compare as ai_compare
from apps.ai.services import ideas as ai_ideas
from apps.ai.services import post_assist as ai_assist
from apps.ai.services import trends as ai_trends
from apps.ai.services import usage as ai_usage
from common.constants.ai import POST_CHAT_MAX_MESSAGES
from common.constants.posts import CHECKPOINT_HOURS
from common.errors import fail
from common.exceptions import AIError
from common.params import int_param, validate
from core.models import Account, AIRun


def _run_out(r: AIRun) -> dict:
    return AIRunSerializer(r).data


def _account(user, account_id: int) -> Account:
    """The account, once the person may use it (404 otherwise)."""
    check_account(user, account_id)
    return Account.objects.get(id=account_id)


@throttled("ai")
@api_view(["GET", "POST"])
def ideas(request):
    user = request.user
    if request.method == "GET":
        account_id = int_param(request, "account_id", required=True)
        check_account(user, account_id)
        latest = AIRun.objects.filter(account_id=account_id, kind="ideas", status="ok").first()
        return Response(
            {
                "configured": llm.configured(),
                "latest": _run_out(latest) if latest else None,
                "runs_today": ai_ideas.runs_today(Account(id=account_id)),
                "running": ai_ideas.running(Account(id=account_id)) is not None,  # a run is being written right now
                "error": background.last_error(account_id, "ideas"),  # the last run failed: why
                "daily_limit": ai_ideas.DAILY_RUN_LIMIT,
                "service_left": ai_usage.service_left(),  # the AI service's allowance for the whole site today
            }
        )

    body = validate(GenerateSerializer, request.data)
    account = _account(user, body["account_id"])
    focus = (body["focus"] or "").strip() or None
    try:
        run = ai_ideas.generate_ideas(account, focus, user.id)
    except AIError as e:
        fail(400, for_viewer(user, str(e), e.superadmin_detail))
    return Response(_run_out(run), status=202)  # still running: the page polls GET until it's done


@throttled("ai")
@api_view(["GET", "POST"])
def brand_trends(request):
    """Brand trends (web search, or the News sources): read the latest run, or start a new one."""
    user = request.user
    if request.method == "GET":
        account_id = int_param(request, "account_id", required=True)
        check_account(user, account_id)
        latest = AIRun.objects.filter(account_id=account_id, kind="trends", status="ok").first()
        acc = Account(id=account_id)
        return Response(
            {
                "configured": llm.configured(),
                "web_search": llm.searches_web(),
                "latest": _run_out(latest) if latest else None,
                "runs_today": ai_trends.runs_today(acc),
                "running": ai_trends.running(acc) is not None,
                "error": background.last_error(account_id, "trends"),
                "daily_limit": ai_trends.DAILY_LIMIT,
                "service_left": ai_usage.service_left(),  # the AI service's allowance for the whole site today
            }
        )

    body = validate(TrendsSerializer, request.data)
    account = _account(user, body["account_id"])
    try:
        run = ai_trends.find_trends(account, user.id)
    except AIError as e:
        fail(400, for_viewer(user, str(e), e.superadmin_detail))
    return Response(_run_out(run), status=202)


@api_view(["GET"])
def ai_run(request, run_id: int):
    """One AI run, read while the page waits for it: Analyse, Chat and Compare answer 202 and finish in the background."""
    run = AIRun.objects.filter(id=run_id).first()
    if not run:
        fail(404, "Not found")
    check_account(request.user, run.account_id)
    return Response(_run_out(run))


@throttled("ai")
@api_view(["GET", "POST"])
def post_assist(request):
    """GET: is Claude connected, and how many analyses are left today. POST: analyse a draft (only on click)."""
    user = request.user
    if request.method == "GET":
        account_id = int_param(request, "account_id", required=True)
        check_account(user, account_id)
        return Response(
            {
                "configured": llm.configured(),
                "runs_today": ai_assist.post_assist_runs_today(Account(id=account_id)),
                "daily_limit": ai_assist.POST_ASSIST_DAILY_LIMIT,
                "service_left": ai_usage.service_left(),  # the AI service's allowance for the whole site today
            }
        )
    body = validate(PostAssistSerializer, _form_data(request, ("focus", "details")))
    account = _account(user, body["account_id"])
    draft = {k: body[k] for k in ("format", "caption", "topic", "industry", "goal", "scheduled_at", "details", "media_attached")}
    try:
        attachment = _attachment(request)
        run = ai_assist.post_assist(
            account, draft, (body["instructions"] or "").strip() or None, user.id, attachment, list(dict.fromkeys(body["focus"]))
        )
    except AIError as e:
        fail(400, for_viewer(user, str(e), e.superadmin_detail))
    return Response(_run_out(run), status=202)  # still running: the page polls GET ai/runs/<id>


@throttled("ai")
@api_view(["GET", "POST"])
def post_chat(request):
    """GET: is Claude connected, messages left today. POST: one chat turn (only when someone clicks Start or sends)."""
    user = request.user
    if request.method == "GET":
        account_id = int_param(request, "account_id", required=True)
        check_account(user, account_id)
        return Response(
            {
                "configured": llm.configured(),
                "web_search": llm.searches_web(),
                "messages_today": ai_chat.post_chat_messages_today(Account(id=account_id)),
                "daily_limit": ai_chat.POST_CHAT_DAILY_LIMIT,
                "service_left": ai_usage.service_left(),  # the AI service's allowance for the whole site today
                "session_limit": POST_CHAT_MAX_MESSAGES,
            }
        )
    body = validate(PostChatSerializer, _form_data(request, json_fields=("messages",)))
    account = _account(user, body["account_id"])
    draft = {k: body[k] for k in ("format", "caption", "topic", "industry", "goal")}
    history = [dict(m) for m in body["messages"]]
    try:
        attachment = _attachment(request)
        run = ai_chat.post_chat(account, draft, history, user.id, attachment, body["web_search"])
    except AIError as e:
        fail(400, for_viewer(user, str(e), e.superadmin_detail))
    return Response(_run_out(run), status=202)


def _form_data(request, json_fields: tuple[str, ...] = ()) -> dict:
    """JSON body as is; a multipart body (sent when a file is attached) as plain fields, with JSON-encoded lists decoded."""
    if not request.content_type.startswith("multipart/"):
        return request.data
    data = {k: request.data.get(k) for k in request.data if k != "attachment"}
    for k in json_fields:
        if data.get(k):
            try:
                data[k] = json.loads(data[k])
            except ValueError:
                fail(422, f"{k} must be JSON")
    return {k: v for k, v in data.items() if v not in (None, "")}


def _attachment(request) -> dict | None:
    """The post's image or carousel PDF, if the page sent one (raises AIError for unreadable files)."""
    upload = request.FILES.get("attachment")
    return ai_assist.read_attachment(upload) if upload else None


@throttled("ai")
@api_view(["POST"])
def compare_posts(request):
    """Compare posts → Ask AI why (only on click)."""
    from statistics import median

    from common.timeutil import as_utc, slot_label, to_local
    from core.models import Post, Snapshot

    user = request.user
    body = validate(ComparePostsSerializer, request.data)
    account = _account(user, body["account_id"])
    posts = list(Post.objects.filter(id__in=body["post_ids"], account=account, deleted_on_linkedin_at__isnull=True))
    if len(posts) != len(set(body["post_ids"])):
        fail(404, "One or more posts were not found in this account")
    latest = body["checkpoint"] == "latest"
    snaps: dict[int, Snapshot] = {}
    for s in Snapshot.objects.filter(post__in=posts) if latest else Snapshot.objects.filter(post__in=posts, checkpoint=body["checkpoint"]):
        if s.post_id not in snaps or CHECKPOINT_HOURS[s.checkpoint] > CHECKPOINT_HOURS[snaps[s.post_id].checkpoint]:
            snaps[s.post_id] = s
    peers = (
        []
        if latest
        else [
            s.impressions
            for s in Snapshot.objects.filter(
                post__account=account, post__deleted_on_linkedin_at__isnull=True, checkpoint=body["checkpoint"], impressions__isnull=False
            )
        ]
    )
    typical = median(peers) if len(peers) >= 5 else None
    data = []
    for p in posts:
        s = snaps.get(p.id)
        local = to_local(as_utc(p.published_at))
        data.append(
            {
                "id": p.ref or f"Post {p.id}",
                "posted_local": local.strftime("%A %Y-%m-%d %H:%M") if p.time_known else local.strftime("%A %Y-%m-%d (time unknown)"),
                "slot_local": slot_label(local) if p.time_known else None,
                "format": p.format,
                "topic": p.topic,
                "goal": p.goal,
                "hashtags": p.hashtags,
                "targeted": p.targeted,
                "numbers": {
                    k: getattr(s, k)
                    for k in ("impressions", "members_reached", "clicks", "reactions", "comments", "reposts", "followers_gained", "video_views")
                }
                if s
                else None,
                **({"numbers_at": s.checkpoint if s else None} if latest else {}),
                "caption": (p.caption or "")[:3000],
            }
        )
    try:
        run = ai_compare.compare_posts(account, data, body["checkpoint"], typical, user.id)
    except AIError as e:
        fail(400, for_viewer(user, str(e), e.superadmin_detail))
    return Response(_run_out(run), status=202)
