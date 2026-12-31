# Decisions

Confirmed decisions, newest first. Add one here when the product owner decides something that shapes the code. A
decision marked **owner** is changed only by the product owner.


## 2026-12-31: Analyse separates risks from tips

Every note from Analyse used to show as an orange "Check before posting" warning, including suggestions such as
"no proof points in the brand kit, so no results were added". The team read those as problems. The AI now returns
`cautions` only for real risks in the draft (an unverified claim, number or name, a client named without permission, a
break of the writing guide) and `tips` (at most 3) for optional improvements such as missing proof points. The page
shows tips as a plain "Make it stronger" part with a link to Brand & audience, never as a warning.

## 2026-12-30: Targeted posts by follower country

Reviewers asked for audience targeting. LinkedIn's Posts API takes a target for organic company page posts
(`distribution.targetEntities`) and refuses one whose audience is 300 members or fewer. A post can now be targeted to
the page's followers in chosen countries. The choices are the follower countries from the last LinkedIn sync, matched to
LinkedIn's geo ids already stored by the sync, so no new LinkedIn calls and no country list in the code; a name that
matches two ids is left out. The editor shows how many followers that is and warns under 300. Other facets (industry,
seniority, job function) can follow the same way. Posts made by hand show the target so the poster sets it on LinkedIn.

## 2026-12-30: Image posts can hold up to 20 images

Reviewers asked for posts with several pictures. LinkedIn's swipeable "carousel" for company pages is a document (PDF)
post, which stays a by-hand format; a multi-image post (a grid of 2 to 20 pictures) is a different post that the Posts
API accepts for company pages. So an image post now holds 1 to 20 images (`planned_posts.images`, replacing the single
image_file / image_alt pair): one posts as before, 2 or more as `content.multiImage`. Images are set in one request
(kept, new, order, alt text), so the editor never leaves a half-changed post. LinkedIn tracks both as image posts.

## 2026-12-30: Content ideas build on current news

Reviewer feedback: Content and Brand ideas were general topics; only News showed what is happening. The idea run now
gets the News sources' current stories (`news_brief.for_ideas`: 20 stories, every topic in turn, target countries
first, no world headlines, no AI cost) and must build at least two post ideas on one, naming the outlet and listing it
in `sources`. Only stories really in that list are kept (links matched ignoring www, slash and query); when the free
model leaves sources out, the story is found by the words of the idea's title and evidence (5+ telling words shared;
measured: real matches 5-14, others at most 3). A post idea without its draft fails the schema check, so the model is
asked once to send it (the free model left drafts out in about half the runs with the longer prompt). Cards show
"In the news" and the linked story.
## 2026-12-29: Trend research reads LinkedIn's own changes and the company's market first

With the free AI service (no web search) trend ideas come from the News sources (`apps/ai/services/news_brief.py`).
They now: read Social Media Today's LinkedIn feed and put up to 6 articles about LinkedIn itself first (from the
publisher feeds only: news API results that merely mention LinkedIn were off-topic); read each topic from the target
countries first (their feeds and what the news APIs already saved, no extra quota), then worldwide, ranking articles
that name the market (country, cities, `news_names`) first; and leave world headlines out. The AI also gets the
page's rising topics (median reach up 20%+ in the last 30 days, 2+ posts each window), at most two LinkedIn ideas,
and every idea must be for the company page (not personal or leadership profiles). An idea whose sources are all
invented is dropped. LinkedIn has no trending-topics API and reading the feed would be scraping, so "LinkedIn trends"
means LinkedIn's platform news plus the page's own numbers.

On every topic, publisher feed articles now get the places first (all but 15 of 60); news API keyword results fill
the rest. Before, newer API hits (stories that only mention a word) pushed the feeds out entirely.

## 2026-12-29: Best time, format and topic live on Content's post ideas, not as Posting cards

Cards like "Schedule posts on Friday 2-4 PM", "Use more article posts" and "More posts on <topic>" only reported a
finding; the Content tab's AI post ideas already act on the same numbers. These three are now "levers"
(`rules.build()["levers"]`, 10%+ over the typical post): the AI gets them and gives each post idea a format and topic,
each idea shows which levers it follows with their numbers, and Create post opens with the next best slot, the format
and the topic filled in. Posting keeps only habit advice that no single post covers (how often, a topic to rethink,
reliance on one format, a posting-time test, a drop in reach). A drop in reach now needs 5+ posts in each 30-day
window (one weak post used to set it off as High priority). The "Performance data" tag and "% supporting posts" chip
were dropped from the cards.

## 2026-12-29: Suggestions move to Tracking by themselves

Implemented / Later / Not implementing on every card was too much work. The app now sees most of it
(`apps/recommendations/services/detect.py`): an AI post idea is done when a post is saved from it in Create post; any data-driven suggestion that
stops appearing was resolved (checklist ticked, leads updated, gap closed). AI ideas never count as resolved just by
disappearing (a new run replaces them). The rest (page set-up, brand, outreach, SEO ideas) have a filled Mark as done
button. Every card has a bin icon to remove one that doesn't apply (with Undo; kept in Tracking as Removed). Later and
the "Not for us" wording were dropped from the screens. Page set-up items, once marked, stay closed for good (they no longer come back
after 90 days); "Post this week" still returns whenever the page goes quiet. A post saved from a brand trend idea
moves it too. Tracking says what the app saw; the team still judges whether
it worked.

## 2026-12-24: The AI writes like each company, from its own settings

Each company's posts should sound like its own, not like the prompts' authors. Brand & audience adds "Always" (rules
every post follows) and "Example posts" (up to 5 posts the team considers just right). Every feature that writes
(Chat, Analyse, Ideas) gets one writing guide: voice, always, avoid, the first language, and the example posts as
style models. Until the team adds examples, the page's three most-engaged posts with a real caption stand in. Trends
gets the rules without examples, and Compare gets neither, since it writes no posts. Saved in the brand settings JSON,
so there's no migration. Knowledge-base lookups also search with the brand's services and audiences, and a word of 4+
letters matches its longer forms ("automat" finds "automation"). Embeddings were left out: they need a new outside
service, which the product owner hasn't approved.
Live checks on the free model (28 Dec): drafts follow the rules and the examples' style, but sometimes copy an
example's lines. An Ideas draft that repeats an example line of 25+ characters is dropped (the idea stays).

## 2026-12-24: The free model thinks little, by feature

The senior developer chose to keep the free OpenRouter model and cut its delay. Measured on a real page: 85-97% of
its output was silent thinking (Ideas thought until it ran out of room and failed). Each feature now has a thinking
budget (`THINK_TOKENS` in `common/constants/ai.py`): none for Analyse, Ideas and Trends, a little for Chat (256 tokens,
so it writes the post instead of asking) and Compare (1,024 tokens: its reasons were weaker without). Answer formats
carry their list limits, so the model is held to them while writing; an answer that is only too long is trimmed and
known leftovers are cleaned, instead of a second round that repeats the whole wait. Measured before → after: Chat
30 → ~15 s, Analyse 60 → 9 s, Compare 120 → 32 s, Ideas failed (371 s) → 79 s, Trends 301 → 54-85 s.

## 2026-12-21: No call to action (CTA) field

The product owner removed CTA from the app: the `cta` column on posts and planned posts (migration 0049, which deletes
the stored values), the field on Create post, Data and Compare, the CTA guess at import, the Excel plan's column, the
"Reuse the CTA style" suggestion, Analyse's call-to-action quick fix and the CTA instructions in the AI prompts.

## 2026-12-21: The AI service can be Claude or a free OpenRouter model

The AI features (ideas, trends, Analyse, the post chat, Ask AI why) no longer call Claude directly: they call one
gateway, `apps/ai/llm.py`, and `AI_PROVIDER` picks the service: `anthropic` (Claude, the default) or `openrouter`
(any OpenRouter model, e.g. a free `:free` one, with `AI_API_KEY` and `AI_MODEL`). Prompts, answer schemas, daily
limits and stored runs (`AIRun`) are the same for both.

- OpenRouter's answers are checked against the same pydantic schemas; a wrong answer is sent back once with what was
  wrong, then the run fails with a plain message. Costs come from OpenRouter's reply ($0 for free models).
- Free OpenRouter models can't search the web, so Trends and the chat's research read the latest articles from the
  News page's sources (`apps/ai/services/news_brief.py`, same rules and budgets as the News page) instead. That costs
  no AI request, which matters with about 50 free requests a day across the whole site.
- Free models may keep prompts to improve their models. The prompts carry the company's posts, numbers and brand
  kit, never personal data (the same rule as for Claude).
- The setting is for the whole server for now; a per-company choice on Settings → AI can come later.

## 2026-12-16: News page with per-source rules

The News page shows news about the company's topics and market from several free sources, because no single free
plan is enough. Each plan has different limits (hundreds of requests a day, or a few), so each source has its own
rules in `common/constants/news.py` (`NEWS_SOURCES`):

- **Publishers' RSS feeds** (no limits) are "live": read when a topic is opened, kept in memory for an hour.
- **News APIs** (NewsData.io, GNews, Currents, APITube) are "stored": saved in `news_articles` and shared by every
  company asking for the same topic and countries, asked again only when the saved list is older than the source's
  refresh interval and its budgets have room (per day, per 30 days, per window, counted from `news_fetches`). A source
  that answers "limit reached" rests. So even a source allowing one request a day keeps showing its last articles.
- **Keys stay on the server** and go in request headers, never in addresses (those are logged). The browser never
  calls a news source; it calls `/api/v1/news`.
- **GNews's free plan is for development only**: its key stays empty on the live site unless the plan is paid.
- **GDELT was left out**: it refused requests from our network even when spaced out.
- **Nothing about the article is copied beyond the headline, link, date, short summary and picture**; the post a person
  starts from an article keeps the headline and link.

## 2026-12-11: Access checks that can't be forgotten

- **People without a company** are let in by a marker on each view (`@without_company()`), not by matching URL
  prefixes. A new view is closed to them by default; a moved route can't open by accident.
- **Every route with an id is swept** with another company's ids (`tests/test_company_isolation.py`), found from the
  URL configuration, so new routes are covered without anyone remembering to add a test. It found one view that
  validated the body before checking access (editing a page); fixed.
- **Throttling** (DRF, per process memory) on sign-in, sign-up, password reset, Claude calls and imports, writes
  only. It stops bursts; the lasting limits stay in the database (`RateEvent`, `AIRun`, `SyncRun`). A shared cache
  (Redis) was not added: it would be a new service for little gain at this size.
- **Manual LinkedIn sync at most once an hour per page**, counting automatic syncs; a failed sync can be retried.
- `common/errors.py` imports DRF's view helpers inside the handler, which breaks an import cycle that appeared when
  DRF's views were loaded before our code (any tool importing `rest_framework.views` first).

## 2026-12-11: Clean app boundaries

- **A brand app.** The company knowledge base, each page's shared documents (checklist, competitors) and the content
  topics moved out of content and pages into `apps/brand/`. They are company knowledge that analytics, ingestion and
  ai read, not posts or page settings. Routes are unchanged.
- **Suggestion rules in recommendations.** `apps/analytics/services/suggestions.py` became
  `apps/recommendations/services/rules.py`: analytics measures, recommendations decides what to suggest and tracks it.
- **Company and team views in accounts.** The company and team endpoints (and their serializers) moved from workspace
  to `apps/accounts/views/` (`auth.py`, `company.py`, `team.py`), next to the services they call. Workspace keeps the
  Settings sections, the market profile and each country's calendar data (`calendar_data.py`, moved from content).
  `stamp()` moved to `common/audit.py` because every app uses it.
- **One app dependency order, tested.** linkedin_client → workspace → accounts → pages → brand → analytics → content →
  ingestion → linkedin_connect → publishing → recommendations → leads → ai → ops. Services, serializers and helpers
  import only apps lower in the order; views, urls and management commands may compose any of them
  (`test_apps_depend_downwards`). This keeps phase 0b's model moves free of import cycles.

## 2026-12-11: Restructure into domain apps (phase 0)

- **Domain apps.** The single `core` app was split into `apps/<domain>/` packages (accounts, workspace, pages,
  linkedin_connect, linkedin_client, ingestion, analytics, ai, content, publishing, recommendations, leads, ops), shared
  code into `common/` and email into `services/`, modelled on the Mozhi AI backend. The names follow the LinkedIn
  Intelligence design (docs/design/).
- **Models stay in `core` for now.** Moving 30 models (including the custom user model) between apps on the live Neon
  database needs state-only migrations and a rehearsal on a copy of real data. That is phase 0b, a separate change.
- **API versioned at `/api/v1/`.** Every route the frontend calls moved under `/api/v1/`. `/api/health`,
  `/api/auth/callback` and `/api/linkedin/callback` stay unversioned because Render, Microsoft and LinkedIn point at
  them. The refresh cookie's path moved to `/api/v1/auth/`, so everyone signs in once after this deploys.
- **DRF serializers for API input.** Pydantic schemas are replaced by DRF serializers (`apps/<app>/serializers.py`)
  validated with `common.params.validate`, which keeps the 422 `[{"loc", "msg"}]` shape the frontend reads. Pydantic
  stays only for checking Claude's structured output.
- **Pinned dependencies and stricter production settings.** Exact versions in the requirements files; HSTS (1 year)
  on by default in `prod.py`, nosniff, `X-Frame-Options: DENY`.

## 2026-12-10: LinkedIn Intelligence plan

The plan in [design/](design/) is the target: own database first, a rate-limited job queue as the only caller of
LinkedIn, 11-checkpoint snapshots, a four-layer data store, and a learning loop that proves suggestions with
experiments. Built in four gated phases ([MILESTONES.md](MILESTONES.md)).

## 2026-12-09: Scheduled posting (owner)

An approved text, image, link or poll post can go out by itself at its planned time ("Post automatically"). The host
has no scheduler, so cron-job.org calls `POST /api/linkedin/scheduled` every 5 minutes with `SCHEDULER_TOKEN`; the
address stays unversioned so the job never has to change. Each post is claimed before it is sent and tried once only:
a lost LinkedIn answer must never post it twice. A post more than 30 minutes late (the timer was down) is not sent and
is flagged for the team; so is one LinkedIn refused. Editing or withdrawing an approved post turns it off.

## 2026-12-08: Post now (owner)

The app posts text, image, link and poll posts on a connected company page (`w_organization_social`). Carousels and
videos are posted by hand and marked as posted. (Scheduled posting was added on 2026-12-09, above.)

## Standing decisions (owner)

- **Company pages only.** Founder and personal profiles are hidden everywhere (`SHOWN_KINDS`).
- **Two roles:** one super admin per company (Owner) and admins.
- **No profile publishing**, removed for good, with the plain-email sign-in log and the one-off FastAPI import.
- **No fake sign-in**, demo login or sample-data mode.
- **Personal data is not copied**: link to `users.id`; emails and IPs used for limits are stored as keyed hashes.
- **Every page and knowledge source belongs to a company** (`NOT NULL`).
- **No fixed market**: country, time zone, currency and industries come from the company's market profile.
