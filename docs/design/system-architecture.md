# LinkedIn Intelligence: system architecture and data design

Plan, 2026-12-10 (arjun). This is the target the phases in [../MILESTONES.md](../MILESTONES.md) build toward; it is not
all built yet. LinkedIn endpoint names and behaviour come from memory of LinkedIn's documentation and must be
confirmed in the Developer Portal before building (see Open questions).

Related: [learning-plan.md](learning-plan.md) (the learning method this system runs) and
[feed-model.md](feed-model.md) (how we think the feed works).

## Summary and design principles

The system pulls LinkedIn data into our own PostgreSQL database through a rate-limited job queue, adds metrics
LinkedIn does not give, and turns them into tested suggestions. No screen ever waits on LinkedIn.

1. **Own database first.** Dashboards and analysis read Neon, never LinkedIn directly.
2. **Never overwrite history.** Numbers that grow get a new dated row. Only today's row, or a day not yet final, may change.
3. **Everything slow is a job.** LinkedIn calls, Claude calls and analysis run in a queue.
4. **One gateway to LinkedIn.** Every call goes through one client that checks the daily budget, logs the call and sorts errors.
5. **Look up once, keep forever.** Names for locations, industries, functions, seniorities and organisations are cached.
6. **Say when data is missing.** Every number carries an "as of" time; a gap shows its reason.
7. **A person always publishes.** The app prepares, checks and reminds; a human presses the button.
8. **Privacy by design.** People are stored as hashed IDs only, tokens are encrypted, no personal data in logs.
9. **Learn, then prove.** Patterns from history are hypotheses; experiments confirm them before they become firm advice.

Scope: company pages only, many companies, current stack (React + Vite on Vercel, Django REST on Render, PostgreSQL
on Neon, Claude, Brevo).

## System overview

Four parts: the React frontend on Vercel, the Django web API and a **worker** on Render, and PostgreSQL on Neon. Only
the worker talks to LinkedIn, Claude and Brevo, so a slow or failing outside service never slows a screen. Copies of
the data: a nightly `pg_dump` (GitHub Actions) to cloud storage, and a Neon branch for Jupyter analysis.

Three paths:

1. **Opening a screen:** browser → Vercel → Django web → PostgreSQL → back. No LinkedIn call.
2. **Syncing:** the scheduler enqueues a job → the worker takes it → the gateway checks the budget and calls LinkedIn
   → the raw response is saved → parsed into clean tables → analytics jobs update the results tables.
3. **Post now:** Django enqueues a P0 job and returns a job ID → the worker uploads media and creates the post → the
   frontend polls the job until it shows posted.

## LinkedIn APIs needed

Thirteen Community Management API endpoints. Only the two lookup endpoints are scarce (2 calls a day each), so their
answers must be cached. Limits are the app-level daily limits seen in the Developer Portal on 2026-12-08; others show
only after the first call.

| # | Endpoint | Returns | Used for | When called | Daily limit seen |
|---|---|---|---|---|---|
| 1 | `organizationAcls` | Pages the member administers, and role | Choosing the page; checking the Owner is still admin | At connect, then weekly | Not yet seen |
| 2 | `posts` (list by author, get, create) | Page posts: text, time, type, media, state, last modified | Post list, formats, edit detection; Post now | Every 6 h, on app open (throttled), every 30 min in posting hours; on publish | Not yet seen |
| 3 | `organizationalEntityShareStatistics` | Impressions, unique impressions, clicks, reactions, comments, reposts, engagement: per post, page or day | Snapshots, daily post metrics, page totals | Snapshot runs, every 6 h, daily | 500 |
| 4 | `videoAnalytics` | Views, viewers, watch time per video | Video comparison and retention | Daily for videos under 14 days; at 24 h, 7 d, 30 d | 500 |
| 5 | `organizationalEntityFollowerStatistics` | Follower demographics; daily follower gains | Audience quality, follower growth | Daily | Not yet seen |
| 6 | `organizationPageStatistics` | Page views by section and device; visitor demographics | Page visits, visitor quality, visitor-to-follower rate | Daily | Not yet seen |
| 7 | `networkSizes` | Total follower count | Daily follower total; reach per follower | Daily | Not yet seen |
| 8 | `socialActions` comments | Comments: text, time, author ID, replies; reply as the page | Conversation quality, reply time, replies from the app | Daily for posts under 14 days; at 24 h and 72 h | Not yet seen |
| 9 | `reactions` | Each reaction and its type | Reaction mix per post | With comments | Not yet seen |
| 10 | `images` (upload) | Upload URL and image ID | Image posts from Post now | On publish | Not yet seen |
| 11 | `geo` (batch get) | Names for location IDs | Readable country and city names | Unknown IDs only, at most once a day | 2 (7 used on 2026-12-08: breached) |
| 12 | `organizationsLookup` (batch get) | Basic organisation details | Page profile; organisation names | Unknown IDs only, at most once a day | 2 |
| 13 | Standardised data: industries, functions, seniorities | Names for demographic IDs | Readable audience labels | Monthly | Not yet seen |

Facts that shape the design (verify each):

- **Demographics are lifetime only.** Daily statistics return totals and gains, not breakdowns, so audience
  breakdowns must be saved as dated snapshots by us.
- **Recent days can be incomplete.** Each daily sync re-fetches the last 3 days, then marks a day final.
- **Daily history is limited** (about 12 months). Anything older exists only in our database: collect from now on.
- **Per-post viewer demographics may not be in the API.** If not, they come from export files, or are estimated from
  page demographics and labelled as an estimate.
- **Versioned API.** Calls go to `/rest/...` with a `LinkedIn-Version: YYYYMM` header. Pin one version, upgrade on purpose.

Permissions to confirm: organisation admin (read or read-write), organisation social read and write, and the social
feed scopes for comments and reactions. Later, if available: `videos` and `documents` upload APIs, organisation
notifications. Not needed: ads, Lead Sync, personal-profile analytics (`memberCreatorPostAnalytics`,
`r_member_postAnalytics`).

## API budget, rate limits and failure handling

Every LinkedIn call passes a budget check first. Every failure falls into one of seven types, each with a fixed
response.

**Budget manager**

- **Limits as config.** Table `api_quota` holds each endpoint's app and member daily limits plus a reserve share
  (default 30%) kept for snapshots and publishing.
- **Check before calling.** The gateway takes one unit with an atomic update; no row back means no budget, and the
  job is deferred.
- **Priorities.** P0 and P1 may use the whole limit; P2 and P3 only the part outside the reserve.
- **Daily reset** at 00:00 UTC (05:30 India time); blocked endpoints reopen.
- **Visible.** Settings → API usage shows used and limit per endpoint.

```sql
UPDATE api_quota
SET used = used + 1
WHERE endpoint = %(endpoint)s
  AND day_utc = %(today)s
  AND (blocked_until IS NULL OR blocked_until <= now())
  AND used < CASE WHEN %(priority)s <= 1 THEN app_limit
                  ELSE floor(app_limit * (1 - reserve_pct)) END
RETURNING used;
```

**Capacity estimate.** At 4 posts a week, one page needs about 14 share-statistics calls a day (about 6 snapshots, 4
six-hourly syncs, 2 daily, 2 on app open). With 500 a day for the whole app, that is roughly 35 pages. Past about 30
pages, apply for the higher access tier. Replace with real counts after the first month.

**Failure types**

| Failure | How it shows | What the system does |
|---|---|---|
| Rate limit | HTTP 429 | Block the endpoint until 00:00 UTC; reschedule after the reset; never retry before |
| Token expired or revoked | HTTP 401 | Try the refresh token once; else mark "needs reconnect", pause the company's jobs, email the Owner |
| Missing permission | HTTP 403 | Turn off that data stream for the company; show the reason in Settings → LinkedIn |
| Post deleted | HTTP 404 on a post | Mark the post deleted; cancel its remaining snapshots |
| Our bug | HTTP 400 or 422 | No retry; dead-letter list; alert the developers |
| LinkedIn or network error | 5xx, timeout, reset | Retry after 1 min, 5 min, 20 min, 1 h with jitter; then dead-letter |
| Unexpected response | Parser fails | Keep the raw response, flag it, alert; reprocess after the fix |

**Rules that keep data safe**

- **Repeat-safe writes**: unique keys such as (post, checkpoint), (post, date), (company, date).
- **One sync per company at a time**: a PostgreSQL advisory lock per company and stream.
- **Partial batches**: keep what came back, retry only the missing ones.
- **Circuit breaker**: if over half the calls to one endpoint fail within 10 minutes, pause it for 15 minutes.
- **No double posts**: a timeout during Post now is never retried blindly; the job first lists recent posts.
- **Visible state**: `sync_state` keeps last success, last error and failure count per company and stream.

## Job queue and schedule

A PostgreSQL-backed queue runs all background work at four priority levels.

- **Queue**: Procrastinate, or django-q2 with its database broker. Jobs live in Neon; no Redis. Celery + Redis only if
  volume grows a lot.
- **Processes**: the web process only enqueues; a worker process runs jobs; the queue's scheduler adds periodic jobs.
- **Render**: the free plan has no background worker and sleeps when idle. Best: a small paid worker. Free fallback:
  an external cron calls a secret `/internal/tick` every 5 minutes, which runs due jobs for about 25 seconds.
- **Neon**: the worker uses the direct (non-pooled) connection; an always-polling worker keeps compute awake.
- **Every job** writes a `job_run` row, has a dedupe key (company + job + time window) and a timeout.

| Level | Meaning | Jobs |
|---|---|---|
| P0 | Now | Publishing, snapshots |
| P1 | High | Recent post sync, recent post stats, token refresh, draft review |
| P2 | Normal | Daily page, follower, engagement and video syncs; lookups |
| P3 | Low | Analytics, AI tagging, suggestions, cleanup |

Daily syncs run at 00:30 UTC, just after the limits reset.

| Job | Priority | Runs | Calls | Writes to |
|---|---|---|---|---|
| `publish.post_now` | P0 | When someone presses Post now | images, posts | post, publish_attempt; plans snapshots |
| `snapshot.capture` | P0 | Every 10 min | Share statistics batched per company; video analytics | post_snapshot |
| `sync.posts_recent` | P1 | Every 6 h; on app open if last run over 1 h; every 30 min in posting hours | posts | post, post_version; plans snapshots |
| `sync.post_stats_recent` | P1 | Every 6 h | Share statistics for posts under 30 days | post_metric_daily (today) |
| `ops.token_refresh` | P1 | Daily | OAuth token endpoint | li_connection |
| `ai.review_draft` | P1 | When the editor asks | Claude | draft_check |
| `sync.page_daily` | P2 | Daily 00:30 UTC | Page statistics (last 3 days) + visitor demographics | page_metric_daily, audience_snapshot |
| `sync.followers_daily` | P2 | Daily 00:30 UTC | Follower statistics, network size | page_metric_daily, audience_snapshot |
| `sync.share_totals_daily` | P2 | Daily 00:30 UTC | Share statistics by day (last 3 days); 30–90-day posts weekly | page_metric_daily, post_metric_daily |
| `sync.engagement` | P2 | Daily; at 24 h and 72 h snapshots | Comments and reactions for posts under 14 days | comment_signal, reaction_mix |
| `sync.video_daily` | P2 | Daily | Video analytics for videos under 14 days | video_metric |
| `lookup.resolve` | P2 | After demographic syncs | geo, organizationsLookup, standardised data (unknown IDs) | ref_* tables |
| `ai.tag_post` | P3 | New or edited post | Claude | post_ai_tags, post_embedding |
| `analytics.recompute` | P3 | After each daily sync | None (pandas) | Scores, labels, curves, best times |
| `analytics.algorithm_card` | P3 | 1st of each month; after 10 new posts | None (statsmodels) | algorithm_card |
| `analytics.outcomes` | P3 | Daily | None | suggestion_outcome, experiment results |
| `suggestions.generate` | P3 | Weekly, Monday morning (company time) | Claude for wording | suggestion |
| `ops.cleanup` | P3 | Daily | None | Deletes raw responses > 60 days, call logs > 90 days |
| `ops.quota_reset` | — | 00:00 UTC | None | api_quota |

## Snapshot schedule

Each post gets 11 snapshots, from 1 hour to 30 days. The existing 1 h, 6 h, 24 h, 48 h and 7 d points stay, so old
data remains comparable.

| Checkpoint | Capture window | What it tells you |
|---|---|---|
| 1 h | ±10 min | First reaction: early speed, first comments |
| 2 h | ±15 min | Small test under way |
| 4 h | ±20 min | Early test phase |
| 6 h | ±30 min | A breakout or a stall starts to show |
| 12 h | ±1 h | Second wave, if any |
| 24 h | ±2 h | Main spread; standard one-day comparison |
| 48 h | ±3 h | Existing point |
| 72 h | ±3 h | Late spread; where most posts slow down |
| 7 d | ±6 h | Standard point for post labels |
| 14 d | ±12 h | Long tail |
| 30 d | ±12 h | Final value, used for business results |

- **Planned at publish**: 11 rows with status `planned` and a target time.
- **Batched**: every 10 minutes, all due snapshots per company in one share-statistics call.
- **Real age stored** in minutes; analysis uses that age, not the label.
- **Late or missed**: inside the window `ok`; outside `late` with the real age; never captured `missed`.
- **Fair comparison** at the same checkpoint; a late snapshot can be interpolated on a log scale.
- **Posts made by hand** are found by the 30-minute check; passed checkpoints become `missed`.
- **Between snapshots**: one daily row per post until 30 days, then weekly until 90 days.
- **Cost**: at most 11 calls per post; about 6 calls a day per page at 4 posts a week.

## Data storage design

Four layers as separate tables in one PostgreSQL database. History is never lost, and any result can be rebuilt from
the layer below. One database because these tables are joined all the time. pgvector stores embeddings. Every table
carries `company_id`; times are UTC.

1. **Raw**: API responses as received, kept 60 days.
2. **Clean**: posts, metrics, audience and decisions, as facts.
3. **Features**: what we add to each post (timing facts, AI tags, scores).
4. **Results**: what analysis produces (labels, curves, the algorithm card, predictions).

| Layer | Table | One row per | Key columns and rule |
|---|---|---|---|
| Raw | `raw_api_response` | API call | company, endpoint, params hash, fetched_at, status, payload (JSONB), parser_version, processed_at. Member IDs hashed; deleted after 60 days |
| Reference | `ref_geo` | Location ID | URN, name, type, country code. Fetched once, kept forever |
| Reference | `ref_taxonomy` | Industry, function or seniority | kind, ID, name, version. Monthly |
| Reference | `ref_organization` | Organisation | URN, name, vanity name, logo. Monthly |
| Clean | `post` | Post | P-ID, URN, source (API, manual, export), published_at, format, text, has_link, link domain, media count, state, draft. Written once |
| Clean | `post_version` | Edit | post, version, text, detected_at |
| Clean | `post_snapshot` | Post × checkpoint | target_at, captured_at, real age, impressions, unique impressions, clicks, reactions, comments, reposts, status. Unique (post, checkpoint); never changed after capture |
| Clean | `post_metric_daily` | Post × day | Cumulative counts, is_final. Today's row updates until final after 3 days |
| Clean | `video_metric` | Video post × capture | views, viewers, watch time |
| Clean | `page_metric_daily` | Company × day | impressions, clicks, engagement, page views by section and device, followers gained, total, is_final |
| Clean | `reaction_mix` | Post × checkpoint | Count per reaction type |
| Clean | `audience_snapshot` | Company × date × audience × facet × value | count. Never overwritten |
| Clean | `post_audience` | Post × facet × value | share %. Only if the API or exports give it |
| Clean | `comment_signal` | Comment | hashed comment and author IDs, created_at, is_reply, by_page, length, label, reply delay. Text not kept after labelling |
| Clean | `suggestion` | Suggestion | type, what, when, for whom, why, evidence, expected effect, confidence, how to measure, source, proven or test |
| Clean | `suggestion_decision` | Decision | implemented, later, not implemented; user, date |
| Clean | `suggestion_outcome` | Evaluated suggestion | before and after windows, adjusted effect, automatic and team verdict |
| Clean | `experiment` | Experiment | hypothesis, variable, arms, primary metric, minimum posts per arm, status, result |
| Clean | `experiment_assignment` | Post or draft in a test | experiment, arm (coin flip), assigned_at |
| Clean | `lead` | Lead | date, source post, industry, company size, stage, value. No personal details |
| Features | `post_features` | Post × feature version | length, lines, hashtags, mentions, question, link position, first-line length, local day/hour/slot, holiday, days since last post, posts that week, followers at posting |
| Features | `post_ai_tags` | Post × prompt version | pillar, topic, hook type, CTA type, tone, bait flags, originality, quality, audience fit |
| Features | `post_embedding` | Post × model | vector (pgvector) |
| Results | `post_score` | Post × checkpoint × metric | page median for format and age, ratio, percentile, label, confidence |
| Results | `post_curve` | Post | curve type, early speed, breakout ratio, half-life |
| Results | `best_time_cell` | Company × weekday × slot × window | median relevant reach, posts, confidence |
| Results | `algorithm_card` | Company × version | period, posts used, effects (factor, effect %, low, high, n, confidence), model version. Monthly; old kept |
| Results | `prediction` | Post or draft × time | basis checkpoint, low, mid, high, actual, error |
| Operations | `li_connection` | Company | page URN, encrypted tokens, scopes, expiry, status |
| Operations | `api_quota` | Endpoint × UTC day | limits, used, reserve share, blocked_until |
| Operations | `api_call_log` | Call | endpoint, status, duration, outcome, job. 90 days |
| Operations | `job_run` | Job run | type, company, status, attempts, items, error |
| Operations | `sync_state` | Company × stream | last success, last error, failures in a row, watermark |
| Operations | `ai_call_log` | Claude call | feature, model, tokens, cost, prompt version, cache hit |
| Operations | `audit_log` | Action | who, what (connect, approve, publish, delete), when |

Example model:

```python
class PostSnapshot(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="snapshots")
    checkpoint = models.CharField(max_length=4)        # "1h", "2h", ... "30d"
    target_at = models.DateTimeField()
    captured_at = models.DateTimeField(null=True)
    age_minutes = models.IntegerField(null=True)       # real age at capture
    status = models.CharField(max_length=8, default="planned")  # planned, ok, late, missed
    impressions = models.IntegerField(null=True)
    unique_impressions = models.IntegerField(null=True)
    clicks = models.IntegerField(null=True)
    reactions = models.IntegerField(null=True)
    comments = models.IntegerField(null=True)
    reposts = models.IntegerField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["post", "checkpoint"], name="one_snapshot_per_checkpoint")]
        indexes = [models.Index(fields=["status", "target_at"])]
```

## Analytics layer

Analysis runs as Python jobs on the worker; results go into results tables the frontend reads. The frontend draws
every chart from numbers; the backend never sends images.

| Tool | Runs on | Used for |
|---|---|---|
| pandas, NumPy | Worker and notebooks | Loading, grouping, derived metrics |
| statsmodels | Worker | Regression on log impressions; mixed models later |
| SciPy | Worker | Mann–Whitney tests and bootstrap intervals |
| scikit-learn | Worker | TF-IDF similarity now; clustering and range predictions at about 150 posts |
| pgvector | Database | Similar-post search on embeddings |
| Claude | Worker | Tagging posts and comments, draft review, wording of suggestions |
| Jupyter + Plotly + SQLAlchemy | Laptop, Neon branch | Exploration only; never deployed |
| One chart library | React frontend | Every chart |

sentence-transformers needs PyTorch, too heavy for a small Render instance: start with TF-IDF; later an embeddings
API (Voyage AI) into pgvector.

Code layout: `analytics/loaders.py` turns querysets into DataFrames; `metrics.py`, `curves.py`, `baselines.py`,
`models.py`, `experiments.py` are pure functions (DataFrame in, DataFrame out), unit-tested with small frames;
`writers.py` bulk-upserts results stamped with a `model_version`.

**Per-post metrics**

| Metric | Calculation | Question |
|---|---|---|
| Engagement rate | (reactions + comments + reposts) ÷ impressions | How engaging was it? |
| Click-inclusive engagement | (reactions + comments + reposts + clicks) ÷ impressions | Including link interest |
| Comment, repost, click rates | Each ÷ impressions | What kind of response? |
| Repeat-view ratio | impressions ÷ unique impressions | Did the same people see it again? |
| Early speed | Impressions per hour at 1 h, 2 h, 4 h | How fast did it start? |
| Breakout ratio | Impressions at 24 h ÷ at 4 h | Did it pass the small test? |
| Curve type | Rules on the snapshot curve: stalled, steady, breakout, late bloomer | How did LinkedIn spread it? |
| Half-life | Time to half of the 30-day impressions | How long does it live? |
| Follower multiple | Unique impressions ÷ followers at posting | Beyond followers? |
| Score vs page | Value ÷ page median (same format and age); percentile → label | Good or bad for this page? |
| Relevant reach | Impressions × share of audience in target segments | The right people? (an estimate when per-post audience is missing) |
| Conversation quality | Discussion comments ÷ all comments | Real conversation? |
| Page reply time | Median minutes until the page replies | Keeping conversations alive? |
| Reaction mix | Share of each reaction type | How was it received? |
| Predicted range | Model from early snapshots: low, mid, high at 7 d | Where is it heading? |

**Per-page metrics**

| Metric | Calculation | Question |
|---|---|---|
| Audience quality index | Share of followers in target countries, seniorities, industries over time | Is the audience getting better? |
| Follows per 1,000 impressions | Followers gained ÷ impressions × 1,000 | Does content turn viewers into followers? |
| Visitor-to-follower rate | Followers gained ÷ unique page visitors | Does the page convince visitors? |
| Consistency score | Posts per week vs target over 7, 30, 90 days; gaps | Posting steadily? |
| Topic fatigue | Trend of a pillar's scores over its recent posts | Overusing a topic? |
| Leads per 1,000 relevant impressions | By pillar and format | Which content brings business? |
| Prediction accuracy | Median error of past predictions | Can we trust the forecasts? |
| Suggestion win rate | Share of implemented suggestions judged "worked" | Does our advice work? |

**Statistics rules**: model the log of impressions, summarise with medians; compare at the same checkpoint and format;
show an effect only with at least 8 posts per group (confidence high: 20+ per group and the interval excludes zero;
medium: interval excludes zero; low otherwise); control for follower growth and seasons; label history results
"pattern" and experiment results "tested".

## Posting pipeline

Eight stages from idea to learning. Pre-publish checks warn but never block; only a person presses publish.

1. **Idea**: from suggestions, the calendar, an Excel plan import or Claude; tagged with a pillar and audience. A
   running experiment assigns its arm here by coin flip.
2. **Draft**: editor with LinkedIn preview, carousel builder, media upload.
3. **Pre-publish checks** (a background job): rules (length, first lines, link, hashtags, mentions, bait phrases, caps,
   emoji density, similarity to the last 90 days, hours since the last post, holiday clash, best-time slot, experiment
   arm); Claude review as structured JSON with a concrete fix per point (cached by text hash, cost logged); history
   match; predicted 7-day range once there is enough history; a pass/warning list.
4. **Approval**: submit, then approve; editing after approval sends it back to draft.
5. **Reminder** at the planned time, in the app and by email.
6. **Publish**: API formats (text, image, link, poll) through `publish.post_now`; manual formats (carousels, videos)
   via Mark as posted, matched to the next synced post by time and text similarity; failures show their type and a
   retry, and an unknown outcome is checked first so nothing posts twice.
7. **Track**: snapshot rows planned, AI tagging queued, experiment arm recorded.
8. **Learn**: curve type and label feed the algorithm card, experiments, suggestions and prediction accuracy.

After publishing, the Conversations page lists new comments; Claude drafts replies and a person sends them.

## Recommendations, experiments and the learning loop

Suggestions come from three sources, are ranked by expected relevant reach and confidence, and are tracked to an
outcome. Loop: ask a question → get the data → compare fairly → check it is real → decide → do it (80% proven, 20%
tests) → measure (before vs after, verdict).

- **Rules**: no post in 9 days, posting outside the best slots, a pillar unused for a month.
- **Statistics**: effects from the page's algorithm card, with confidence.
- **Claude**: strategy ideas and wording. Claude never supplies numbers; all evidence comes from the database.
- **Ranking**: expected uplift in relevant reach × confidence × business weight − fatigue penalty.
- **80/20 planner**: about 80% of planned posts follow proven patterns, about 20% are tests.
- **Experiments**: one hypothesis, one variable, two arms, one primary metric, minimum posts per arm (default 10);
  coin-flip assignment; medians, Mann–Whitney, log regression, confidence interval; verdict supported / not
  supported / inconclusive. Starting backlog: link vs none; specific question vs none; carousel vs single image; short
  vs long; question hook vs statement; morning vs midday.
- **Closing the loop**: decisions (Implemented, Later, Not implemented); outcomes after 30 days against the expected
  trend; low-win-rate types get lower confidence; monthly algorithm-card re-check flags "LinkedIn behaviour may have
  changed"; across pages (10+ active pages) a mixed-effects model with each company's agreement.

## Backend modules and REST API

Thirteen Django apps, each with one job. The web process serves the REST API and enqueues work; the worker runs
everything that touches LinkedIn, Claude or pandas.

| App | Responsibility | Today in this repo |
|---|---|---|
| accounts | Users, companies, roles, invitations, sessions, Microsoft sign-in | `apps/accounts` (+ `apps/workspace` for the company, team, settings) |
| linkedin_connect | OAuth connect, page choice, encrypted tokens, token refresh | `apps/linkedin_connect` |
| linkedin_client | The single gateway: versioned headers, paging, budget check, call log, error types, raw save | `apps/linkedin_client` (budget and log: phase 1) |
| ingestion | Sync jobs, raw-to-clean parsing, lookup cache | `apps/ingestion` |
| jobs | Queue set-up, schedules, job runs, dead-letter list, locks | Phase 1 |
| analytics | pandas and statsmodels calculations that write the results tables | `apps/analytics` |
| ai | Claude calls, versioned prompts, cost log, daily caps, cache | `apps/ai` |
| content | Drafts, versions, media, carousel builder, Excel import, calendar, holidays, knowledge base, pillars | `apps/content` (+ `apps/pages` for tracked pages) |
| publishing | Approval workflow, Post now, Mark as posted, publish attempts | `apps/publishing` (approval views in `apps/content`) |
| recommendations | Rules, ranking, experiments, decisions, outcomes, algorithm card | `apps/recommendations` |
| leads | Leads, pipeline, attribution to posts | `apps/leads` |
| notifications | Reminders and alerts by email and in the app | Phase 1 |
| ops | Health check, API usage, audit log | `apps/ops` |

Planned API groups (served under `/api/v1/` in this repo):

| Group | Main endpoints |
|---|---|
| Auth and team | `auth/*`, `company/`, `team/` |
| LinkedIn | `linkedin/connect`, `/callback`, `/status`, `/sync` (enqueues; throttled) |
| Dashboard | `dashboard/summary?period=` |
| Posts | `posts/`, `posts/{id}/` + `/snapshots`, `/curve`, `/audience`, `/conversation`, `/similar` |
| Audience | `audience/followers`, `/visitors`, `/quality` |
| Insights | `insights/algorithm-card`, `/best-times`, `/formats`, `/pillars`, `/consistency` |
| Experiments | `experiments/`, `experiments/{id}/results` |
| Suggestions | `suggestions/`, `/{id}/decision`, `/{id}/outcome` |
| Drafts and publishing | `drafts/` + `/{id}/check`, `/submit`, `/approve`, `/publish`, `/mark-posted` |
| Calendar, leads, brand | `calendar/`, `leads/`, `brand/*` |
| Settings | `settings/market`, `/audience`, `/thresholds`, `/pillars` |
| Operations | `ops/api-usage`, `ops/sync-status`, `jobs/{id}` |
| AI | `ai/ideas`, `/trends`, `/chat` |
| Internal | `/internal/tick` (secret header; only with an external cron) |

Conventions: every analytics response has `data`, `as_of`, `missing` (reasons), `confidence` and `n_posts`; long
tasks (draft check, publish, AI chat, manual sync) return 202 with a `job_id` and the frontend polls `jobs/{id}`;
every query is filtered to the user's company by a base queryset and a DRF permission class.

## Frontend pages

Today's ten screens stay; six are added: Post detail, Audience, Insights, Experiments, Conversations and an internal
Admin page. Every chart shows when its data is from and why anything is missing.

| Page | Status | What it shows |
|---|---|---|
| Dashboard | Extended | KPI tiles vs previous period, trends, top posts, data-freshness bar, token-expiry and quota alerts |
| Posts | Extended | P-ID, date, format, pillar, 7-day impressions, relevant reach, label, curve type, experiment arm |
| Post detail | New | Growth curve vs the page's median band, checkpoints, breakout ratio, reaction mix, conversation, audience, AI tags, predicted vs actual, similar posts, leads, edit history |
| Audience | New | Follower and visitor demographics over time, audience quality index |
| Insights | New | The algorithm card with intervals, best-time heatmap, curve-type mix, early signals, changes since last month |
| Experiments | New | Running and finished tests, progress per arm, results, myth tracker |
| Suggestions | Extended | Evidence and confidence, proven or test, decisions, outcome chart, win rate |
| Calendar | Extended | Planned and published posts, holidays, events, best-time overlay, experiment slots |
| Create post | Extended | Editor, preview, carousel builder, check panel, experiment arm banner |
| Publishing | Extended | Draft to posted or failed, approvals, Post now, Mark as posted with match confirmation |
| Conversations | New | Comments that need a reply, Claude-drafted replies, send as the page, reply time |
| Leads, Brand, Account | Existing / extended | Leads and attribution; knowledge base, competitors, pillars, audiences; sign-in and account |
| Settings | Extended | Market, segments, thresholds, LinkedIn connection, API usage and sync health, AI usage and cap, team |
| Admin | New, internal | Job monitor, dead-letter list with retry, API budget and AI cost across companies |

Patterns: React Query for every call (`refetchInterval` while a job runs); shared MetricTile, TrendChart, CurveChart,
Heatmap, EffectBars, ConfidenceBadge, FreshnessBadge, MissingDataNotice; one chart library; times in the company's
time zone, database in UTC.

## Security, privacy and operations

- **Tokens** encrypted at rest (Fernet key in the environment, rotated yearly); never reach the frontend.
- **People**: member IDs from comments and reactions stored as HMAC hashes. **Comment text** used only for labelling,
  kept at most 60 days in the raw layer.
- **Tenant isolation**: every model has `company`; a base manager and a DRF permission filter by it; tests check that
  cross-company access fails. **Audit log** for connect, disconnect, approve, publish, delete. **Own throttling**
  (e.g. manual sync at most once an hour per company). **LinkedIn's API Terms**: check storage limits per data kind.
- **Backups**: nightly `pg_dump` via GitHub Actions; 30 daily and 12 monthly copies; quarterly restore test; Neon
  point-in-time restore for recent mistakes. **Analysis on copies** (Neon branch or weekly Parquet export).
- **Alerts** from `job_run` and `sync_state`: daily sync failed, token expiring in 14/7/1 days, endpoint blocked,
  dead-letter list not empty, AI spend over cap. Sentry optional.
- **Testing**: parsers against saved sample responses, analytics functions against small DataFrames, a contract test
  per endpoint when the API version changes. **Environments**: development (separate LinkedIn app if possible),
  staging on a Neon branch, production.

## Rollout phases

| Phase | Contents | Gate to pass |
|---|---|---|
| 1 Foundation | Gateway client, budget manager, queue and worker, raw and clean tables, 11-checkpoint snapshots, lookup cache, token refresh, failure handling, API usage page, nightly backups | 7 days of syncs with no lost snapshots and no quota breach |
| 2 Visibility | Derived metrics, baselines and labels, curve types, Post detail and Audience pages, pre-publish rule checks and Claude review | Every new post gets a curve type and a label automatically |
| 3 Learning | Experiments with coin-flip assignment, algorithm card v1, suggestion outcomes, monthly re-check, Insights and Experiments pages | First experiment finished and about 40 posts in history |
| 4 Prediction and scale | Predicted ranges, 80/20 planner, embeddings, Conversations page, cross-page learning with consent, higher API tier past about 30 pages | — |

## Open questions to verify

- [ ] Which API products and scopes the app has (Developer Portal → Products and Auth).
- [ ] Daily limits for endpoints not yet called: follower statistics, page statistics, posts, comments, reactions.
- [ ] The maximum number of post URNs in one share-statistics call.
- [ ] Whether per-post viewer demographics are available through the API for company posts.
- [ ] Whether daily statistics include unique impressions, how far back daily data goes, how many recent days are incomplete.
- [ ] How LinkedIn post links (activity IDs) map to the post URNs the statistics API uses.
- [ ] Whether the videos and documents upload APIs are open to the app.
- [ ] Refresh-token availability and token lifetimes for the app.
- [ ] LinkedIn's API Terms: storage limits per data kind; whether aggregated data may be used across customers.
- [ ] Render plan: background worker and cron. Neon plan: compute hours with an always-on worker.
- [ ] Where the current app's per-post audience data comes from: the API or export files.
