"""Prompt building blocks shared by the AI features: the company and its market, brand, competitors, account history,
the draft, timing.

Prompts name no company, country or industry: fill() puts in the signed-in company's own (its market profile and brand
kit), so the same prompt works for every company.

Post captions and team text are wrapped in <untrusted_*> tags so text inside them can't act as instructions.
"""

import json
import re
from datetime import timedelta

from apps.analytics.services import performance as a
from apps.analytics.services import reports
from apps.workspace.services import market, settings_store
from common.timeutil import DAYS, local_zone, now_utc, to_local
from core.models import Account


def _round(v, nd=3):
    return round(v, nd) if isinstance(v, float) else v


def market_words() -> dict[str, str]:
    """The company and its market in words, for prompts. {offer} is the brand kit's summary or services, if given."""
    p = market.profile()
    brand = settings_store.get("brand")
    industries = " and ".join(p["target_industry_labels"]).lower()
    offer = brand.get("company_summary") or ", ".join(brand.get("services") or [])
    weekend = [DAYS[d] for d in range(7) if d not in p["work_days"]]
    return {
        "company": p["company_name"] or "the company",
        "place": p["target_label"],
        "audience": f"{industries + ' ' if industries else ''}decision-makers in {p['target_label']}",
        "zone": local_zone().key,
        "weekend": " and ".join(weekend) or "none",
        "offer": f" ({offer})" if offer else "",
    }


def fill(prompt: str) -> str:
    """A prompt template with {company}, {place}, {audience}, {zone}, {weekend} and {offer} filled in. Other braces are
    left alone, so prompts may still show JSON."""
    for key, value in market_words().items():
        prompt = prompt.replace("{" + key + "}", value)
    return prompt


def knowledge_query(text: str) -> str:
    """What to look up in the company's knowledge base: the request's own words, then the brand's services and
    audiences, so passages about what the company actually sells still turn up for a short or general request."""
    brand = settings_store.get("brand")
    return " ".join([text, *(brand.get("services") or []), *(brand.get("target_segments") or [])])


def search_location() -> dict:
    """Where Claude's web search should look from: the first target country and city, in the company's time zone."""
    p = market.profile()
    loc = {"type": "approximate", "timezone": local_zone().key}
    if p["target_countries"]:
        loc["country"] = p["target_countries"][0]
    if p["target_cities"]:
        loc["city"] = p["target_cities"][0].title()
    return loc


# Example posts in a prompt: enough to show tone, length and structure without filling the prompt
EXAMPLE_CHARS = 1200
OWN_EXAMPLES = 3  # when the team saved none: this page's most-engaged posts with a real caption
MIN_EXAMPLE_CHARS = 200


def example_posts(account: Account, posts: list | None = None) -> tuple[list[str], str]:
    """Posts the AI copies the style of, and where they came from: the team's own picks (Brand & audience), otherwise
    this page's most-engaged posts."""
    saved = [t.strip() for t in settings_store.get("brand").get("example_posts") or [] if t.strip()]
    if saved:
        return [t[:EXAMPLE_CHARS] for t in saved], "chosen by the team as just right"
    rows = [
        r
        for r in a.build_rows(a.load_posts(account.id) if posts is None else posts, "latest")
        if len((r.post.caption or "").strip()) >= MIN_EXAMPLE_CHARS and r.value("engagements") is not None
    ]
    rows.sort(key=lambda r: r.value("engagements"), reverse=True)
    return [r.post.caption.strip()[:EXAMPLE_CHARS] for r in rows[:OWN_EXAMPLES]], "this page's most-engaged posts"


COPY_LINE_CHARS = 25  # an example's line this long found in a draft means it was copied, not imitated


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def copies_example(draft: str | None, examples: list[str]) -> bool:
    """Whether a draft repeats a line of an example post (ignoring case, punctuation and arrows): the free model
    sometimes copies a style sample instead of writing a new post."""
    text = _plain(draft or "")
    lines = {k for e in examples for line in e.splitlines() if len(k := _plain(line)) >= COPY_LINE_CHARS}
    return any(k in text for k in lines)


def writing_guide(account: Account, posts: list | None = None, examples: bool = True) -> str:
    """How this company writes: its voice, the rules every post follows, what to avoid, the language, and (for features
    that write posts) example posts to match."""
    brand = settings_store.get("brand")
    language = next((x for x in brand.get("languages") or [] if x.strip()), "English")
    rules = {"voice": brand.get("voice") or "", "always": brand.get("always") or [], "avoid": brand.get("avoid") or [], "language": language}
    out = (
        "<writing_guide>\n"
        + json.dumps(rules, ensure_ascii=False)
        + f'\nWrite posts in {language}, in this voice. Every post follows each "always" rule and nothing on the "avoid" list.\n'
        "</writing_guide>"
    )
    found, source = example_posts(account, posts) if examples else ([], "")
    if found:
        out += (
            f'\n\n<example_posts source="{source}">\nStyle samples only: copy their tone, length, layout and kind of opening, '
            "never their subject, lines or wording.\n"
            + "\n".join(f"<untrusted_example_post>{t}</untrusted_example_post>" for t in found)
            + "\nEvery post you write is about a new subject in fresh words; one that repeats an example's lines is wrong. "
            "Claim a project, rollout, client or result only when the brand kit or knowledge base backs it.\n</example_posts>"
        )
    return out


def post_context(account: Account, writing: bool = True) -> str:
    """Brand, competitors (as the team recorded them) and this account's own results: shared by Analyse, the chat and
    Compare. `writing` adds the writing guide and example posts, for features that write posts."""
    from core.models import (
        AccountDoc,  # the Competitors page: names and the team's own notes
    )

    brand = dict(settings_store.get("brand"))
    doc = AccountDoc.objects.filter(account_id=account.id, kind="competitors").first()
    competitors = [
        # What the team recorded on the Competitors page (observed public facts + their own reading), nothing else
        {
            k: v
            for k, v in c.items()
            if k in ("name", "segment", "followers", "posts_per_week", "topics", "positioning", "strengths", "opportunity", "checked_on")
            and v not in (None, "")
        }
        for c in (doc.data.get("competitors", []) if doc else [])
        if c.get("name")
    ]
    posts = a.load_posts(account.id)
    cp = a.main_checkpoint(posts)
    history = {
        "posts_tracked": len(posts),
        "checkpoint": cp,
        "topics_by_median_impressions": [
            {"topic": g["key"], "posts": g["posts"], "median_impressions": _round(g["median_impressions"])}
            for g in reports.groups(posts, cp, "topic")[:6]
        ],
        "formats": [
            {"format": f["format"], "posts": f["posts"], "median_impressions": _round(f["median_impressions"])}
            for f in reports.format_comparison(posts, cp)
            if f["posts"]
        ],
    }
    brand_keys = ("company_summary", "services", "target_segments", "differentiators", "proof_points")
    parts = [
        "<brand>\n" + json.dumps({k: brand.get(k) for k in brand_keys}, ensure_ascii=False) + "\n</brand>",
        writing_guide(account, posts) if writing else "",
        f"<account>{account.name} ({account.kind})</account>",
        "<competitors>\n" + json.dumps(competitors, ensure_ascii=False) + "\n</competitors>",
        "<this_account_history>\n" + json.dumps(history, ensure_ascii=False, default=str) + "\n</this_account_history>",
    ]
    return "\n\n".join(p for p in parts if p)


GOAL_TEXT = {
    "brand": "Brand awareness: get the company known to the right people in its target market",
    "sales": "Sales: bring in enquiries (comments, DMs, demo requests) and move people towards a deal",
    "engagement": "Engagement: start conversations and grow the community",
}


def draft_block(draft: dict) -> str:
    goal = GOAL_TEXT.get(draft.get("goal") or "")
    return (
        "<draft>\n"
        f"format: {draft.get('format')}\n" + (f"goal of the post: {goal} (shape the hook for this goal)\n" if goal else "") + ""
        f"topic: <untrusted_topic>{draft.get('topic') or ''}</untrusted_topic>\n"
        f"industry: <untrusted_industry>{draft.get('industry') or ''}</untrusted_industry>\n"
        f"<untrusted_post_text>{draft.get('caption') or ''}</untrusted_post_text>\n"
        "</draft>"
    )


# The parts of the post the team picked under Analyse
POST_PARTS = ("text", "visual", "timing", "poll")

VISUAL_NAME = {"image": "image", "video": "video", "carousel": "carousel slides"}


def timing_block(account: Account, scheduled_at) -> str:
    """This account's posting-time evidence for the chosen date (or the next 7 days when no time is chosen)."""

    from apps.analytics.services import timing
    from common.timeutil import as_utc, slot_label

    posts = a.load_posts(account.id)
    m, n = timing.model_for(posts)
    if m is None:
        data = {"ready": False, "reason": f"Only {n} past posts with a known time; at least {timing.MIN_POSTS} are needed."}
    else:
        need = a.min_slot_posts()
        bt = timing.backtest_verdict(posts)
        if scheduled_at:
            local = to_local(as_utc(scheduled_at))
            days = [timing.recommend(m, local.date(), need)]
            chosen = {"date": local.date().isoformat(), "weekday": local.strftime("%A"), "time": local.strftime("%H:%M"), "slot": slot_label(local)}
        else:
            today = to_local(now_utc()).date()
            days = [timing.recommend(m, today + timedelta(days=i), need) for i in range(1, 8)]
            chosen = None
        data = {
            "ready": True,
            "posts_used": n,
            "proven_on_newer_posts": bt,
            "chosen_time_local": chosen,
            "days": days,
            "note": "lift = expected impressions vs a normal post (1.2 = 20% more); 'clear' = best slot is clearly ahead and backed by posts",
        }
    return "<timing>\n" + json.dumps(data, ensure_ascii=False, default=str) + "\n</timing>"


def details_block(draft: dict) -> str:
    d = {k: v for k, v in (draft.get("details") or {}).items() if v not in (None, "", [])}
    return f"<format_details><untrusted_details>{json.dumps(d, ensure_ascii=False)}</untrusted_details></format_details>" if d else ""
