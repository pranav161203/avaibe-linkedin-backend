# API contract

Every route the React app calls, by app. Source of truth: `config/urls.py` and `apps/<app>/urls.py`. Update this file
in the same commit as a route change.

## Conventions

- **Base path:** `/api/v1/`. No trailing slashes.
- **Unversioned on purpose** (something outside this repo points at them): `GET /api/health`,
  `GET /api/auth/callback`, `GET /api/linkedin/callback`, `POST /api/linkedin/scheduled`.
- **Auth:** the `avaibe_access` cookie (JWT, httpOnly). Unless marked *anyone*, a route needs a signed-in person.
  Writes need the CSRF header. Details: [auth.md](auth.md).
- **Roles:** *owner* = the company's super admin (`superadmin` in code). *signed in* = owner or admin.
- **Scope:** every route only sees the signed-in person's company. A page (`account_id`) of another company is a 404.
- **Errors:** `{"detail": "..."}`. Invalid input is 422 with `{"detail": [{"loc": ["field"], "msg": "..."}]}`.
- **Too many requests:** 429 `{"detail": "Too many requests. Try again in N seconds."}` on sign-in, sign-up and
  password reset (per network), AI calls and file imports (per person). Only writes count. Rates:
  `DEFAULT_THROTTLE_RATES` in `config/settings/base.py`.
- **Input** is validated by the DRF serializers in `apps/<app>/serializers.py`.

## Platform (unversioned)

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/api/health` | anyone | 200 `{"status": "ok"}` when the database is reachable, 503 otherwise. `?whoami=1`: the caller's address as the app sees it (to set `TRUSTED_PROXY_COUNT`) |
| GET | `/api/auth/callback` | anyone | Microsoft sends the browser back here after sign-in (registered redirect URI) |
| GET | `/api/linkedin/callback` | anyone, valid state | LinkedIn sends the browser back here after a page admin approves the connection (registered redirect URL) |
| POST | `/api/linkedin/scheduled` | the outside timer (`Authorization: Bearer <SCHEDULER_TOKEN>`; 403 otherwise, or when the token isn't set) | Posts the scheduled posts that are due: `{"posted", "failed", "missed"}` |

## accounts: sign-in, company, team (`apps/accounts`)

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/api/v1/auth/me` | anyone | Who is signed in, their company, sign-in options, pending invitations; sets the CSRF cookie |
| POST | `/api/v1/auth/login` | anyone | Email + password → cookies (locks after repeated failures) |
| POST | `/api/v1/auth/refresh` | refresh cookie | New access and refresh tokens (rotation) |
| POST | `/api/v1/auth/logout` | signed in | Ends this session |
| POST | `/api/v1/auth/password` | signed in | Change (or first set) your password |
| POST | `/api/v1/auth/account/delete` | signed in | Delete your own account (an owner's company goes with it) |
| GET | `/api/v1/auth/sessions` | signed in | Your signed-in devices |
| DELETE | `/api/v1/auth/sessions/<session_id>` | signed in | Sign out one device |
| POST | `/api/v1/auth/sessions/sign-out-others` | signed in | Sign out all other devices |
| POST | `/api/v1/auth/password-reset/request` | anyone | Email a reset link |
| GET | `/api/v1/auth/password-reset/check?token=` | valid link | Which account the link is for |
| POST | `/api/v1/auth/password-reset` | valid link | Set the new password |
| GET | `/api/v1/auth/invitation?token=` | anyone | What an invitation link is for |
| POST | `/api/v1/auth/invitations/<invitation_id>/accept` | signed in, no company | Join the company that invited your email |
| POST | `/api/v1/auth/signup` | valid invitation | Personal details + password → account, signed in |
| POST | `/api/v1/auth/register` | anyone | Create an account: emails a confirmation link |
| POST | `/api/v1/auth/register/confirm` | valid link | Confirm the email → the person is created and signed in |
| GET | `/api/v1/auth/microsoft` | anyone | Start Microsoft sign-in (full-page redirect) |
| GET | `/api/v1/company` | signed in | Your company (404 without one) |
| POST | `/api/v1/company` | signed in, no company | Add your company; you become its owner; its LinkedIn page becomes the first page |
| PUT | `/api/v1/company` | owner | Change name, website, country, industry, default page |
| POST | `/api/v1/company/delete` | owner | Delete the company and all its data; you keep your account |
| GET | `/api/v1/company/setup` | signed in | First steps and which are done, checked live: `{steps: [{key, done}], done, total}`; keys brand, audience, linkedin, knowledge, team |
| GET | `/api/v1/team` | signed in | Members, owner, admins (invitations: owner only) |
| POST | `/api/v1/team` | owner | Invite an admin by email |
| DELETE | `/api/v1/team/<user_id>` | owner | Take an admin out of the company |
| POST | `/api/v1/team/<user_id>/transfer-ownership` | owner | Make that admin the owner |
| DELETE | `/api/v1/team/invitations/<invitation_id>` | owner | Revoke an invitation |
| POST | `/api/v1/team/invitations/<invitation_id>/renew` | owner | New link for an invitation |

## workspace: settings (`apps/workspace`)

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/api/v1/settings` | signed in | All Settings sections (audience, performance, brand, market...) |
| GET | `/api/v1/settings/ai` | signed in | Which AI service is used (provider, model, web search or news), whether it is configured; `today.service` (the service's daily allowance for the whole site: limit, used, left, resets_at) and with `?account_id` `today.page` (each feature's runs for that page against its limit); key hint and usage (this month by feature, runs per day for 30 days, last run) for the super admin |
| PUT | `/api/v1/settings/<section>` | owner | Save one section |
| POST | `/api/v1/settings/<section>/reset` | owner | Reset one section to the defaults |

## pages: LinkedIn company pages (`apps/pages`)

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/api/v1/accounts` | signed in | The company's pages |
| POST | `/api/v1/accounts` | owner | Add a company page (name + LinkedIn link) |
| PUT | `/api/v1/accounts/<account_id>` | owner | Change a page's name and link |
| DELETE | `/api/v1/accounts/<account_id>` | owner | Remove a page with everything under it (not the last one) |
| GET | `/api/v1/accounts/<account_id>/page-audience` | signed in | Follower and visitor demographics |
| GET | `/api/v1/accounts/<account_id>/page-daily` | signed in | Page numbers per day |
| GET | `/api/v1/accounts/<account_id>/targets` | signed in | The page's followers by country, industry and seniority, for targeting a post: `{"followers", "geos" \| "industries" \| "seniorities": [{"code", "name", "followers"}]}` (from the last LinkedIn sync; empty without one) |

## brand: knowledge base and page documents (`apps/brand`)

| Method | Path | Who | What |
|---|---|---|---|
| GET, POST | `/api/v1/knowledge` | signed in | Knowledge sources; add one (text or file) |
| GET | `/api/v1/knowledge/search` | signed in | Search the knowledge base |
| GET, PUT, DELETE | `/api/v1/knowledge/<source_id>` | signed in | One source |
| GET, PUT | `/api/v1/accounts/<account_id>/docs/<kind>` | signed in | A shared page document (checklist, competitors) |

## linkedin_connect (`apps/linkedin_connect`)

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/api/v1/accounts/<account_id>/linkedin` | signed in | The page's connection and sync status (never tokens) |
| DELETE | `/api/v1/accounts/<account_id>/linkedin` | owner | Disconnect |
| POST | `/api/v1/accounts/<account_id>/linkedin/connect` | owner | Start connecting: returns LinkedIn's sign-in address |
| POST | `/api/v1/accounts/<account_id>/linkedin/page` | owner | Choose which of the member's pages this is |
| POST | `/api/v1/accounts/<account_id>/linkedin/sync` | signed in | Sync now, at most once an hour per page (429 when too soon; a failed sync can be retried at once). `only_if_due`: only if the last attempt is over 6 hours old |
| GET | `/api/v1/linkedin/usage` | signed in | LinkedIn API calls today against the daily budget, per day, last sync |

## content: posts, planner, calendar (`apps/content`)

| Method | Path | Who | What |
|---|---|---|---|
| GET, POST | `/api/v1/posts` | signed in | List posts with snapshots; add a post |
| GET, PUT, DELETE | `/api/v1/posts/<post_id>` | signed in | One post |
| PUT, DELETE | `/api/v1/posts/<post_id>/snapshots/<checkpoint>` | signed in | A post's numbers at a checkpoint |
| PUT | `/api/v1/posts/<post_id>/audience` | signed in | A post's audience breakdown |
| GET | `/api/v1/calendar` | signed in | Calendar for a date range: posts, planned posts, holidays, events, best times |
| GET | `/api/v1/calendar/items` | signed in | Calendar items only |
| GET, POST | `/api/v1/planner` | signed in | The publishing queue; add a planned post (optional `suggestion_key`: the AI idea it came from, which then moves to Tracking; optional `target_geos`, `target_industries`, `target_seniorities`: codes from targets, so the post shows in the feed only to followers who match. Planned posts carry each as `[{"code", "name"}]`) |
| GET | `/api/v1/planner/import/template` | signed in | The Excel plan template |
| POST | `/api/v1/planner/import` | signed in | Import a plan from Excel |
| PUT, DELETE | `/api/v1/planner/<planned_id>` | signed in | Edit or delete a planned post |
| POST | `/api/v1/planner/<planned_id>/images` | signed in | Set an image post's images in one step (multipart): `layout` = JSON list in posting order, each `{"keep": <image id>}` or `{"new": <index into files>}` with optional `alt`; `files` = the new images (JPG, PNG or GIF up to 10 MB, 20 in all). Images left out are removed. Planned posts carry `images: [{"id", "alt"}]`; 2 or more post as a multi-image post |
| GET | `/api/v1/planner/<planned_id>/images/<image_id>` | signed in | One of its images |
| GET, POST, DELETE | `/api/v1/planner/<planned_id>/media` | signed in | Its media file (carousel PDF, video) |
| POST | `/api/v1/planner/<planned_id>/mark-posted` | signed in | Mark as posted by hand, with the post's link |
| POST | `/api/v1/planner/<planned_id>/publish` | signed in | Post now on the connected company page |
| POST | `/api/v1/planner/<planned_id>/approve` | signed in | Approve for its planned time. `{"now": true}`: it goes out now; `{"auto": true}`: the app posts it by itself at its planned time (text, image, link, poll on a connected page; the time must be in the future). Planned posts carry `auto_publish`, `auto_publish_until` and `publish_error` |
| POST | `/api/v1/planner/<planned_id>/unapprove` | signed in | Withdraw the approval |

## analytics (`apps/analytics`)

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/api/v1/analytics/overview` | signed in | KPIs against the previous period, best posts, formats, audience |
| GET | `/api/v1/analytics/suggestions` | signed in | Rule-based suggestions with evidence and confidence; `levers`: the slot (with `next_at`, its next local start), format and topic that beat the typical post by 10%+, or null |
| POST | `/api/v1/analytics/similar-posts` | signed in | Past posts most like a draft, with their results |
| GET | `/api/v1/analytics/due-snapshots` | signed in | Snapshots that are due to be recorded |

## recommendations (`apps/recommendations`)

| Method | Path | Who | What |
|---|---|---|---|
| GET, PUT | `/api/v1/suggestions/decisions` | signed in | The team's decision per suggestion (done / removed; `later` is still accepted) |
| POST | `/api/v1/suggestions/check` | signed in | The data-driven suggestions on the page now (`items`: key, title, area); moves the followed or no-longer-shown ones to Tracking, answers `moved` |
| GET | `/api/v1/suggestions/records` | signed in | Done and removed suggestions with before / after numbers; `how` says what the app saw when it moved one by itself |
| PUT | `/api/v1/suggestions/records/<record_id>` | signed in | The team's verdict on one |

## ai: AI features (`apps/ai`, through `apps/ai/llm.py`)

| Method | Path | Who | What |
|---|---|---|---|
| GET, POST | `/api/v1/ai/ideas` | signed in | Last strategy ideas (a post idea also has `format` and `topic`; any idea may have `sources`: the news stories it builds on, `[{title, url}]`); generate new ones. POST answers 202 with the run still `running` (it finishes in the background); GET has `running` and `error` (why the last run failed) |
| GET, POST | `/api/v1/ai/trends` | signed in | Last brand trends; generate new ones, like ideas: 202, then poll GET (`web_search`: false when they come from the News sources) |
| GET, POST | `/api/v1/ai/post-assist` | signed in | The AI's review of a draft. POST answers 202 with the run `running`; poll `ai/runs/<run_id>` |
| GET, POST | `/api/v1/ai/post-chat` | signed in | Chat with the AI about a draft (`web_search`: false when research reads the News sources). POST answers 202; poll `ai/runs/<run_id>` |
| POST | `/api/v1/ai/compare-posts` | signed in | Compare posts and explain the difference (`checkpoint`: a common age, or `latest` when the posts share none: each post's newest figures with their age). Answers 202; poll `ai/runs/<run_id>` |
| GET | `/api/v1/ai/runs/<run_id>` | signed in | One AI run: `status` running, ok (with `result`) or error (with `error`) |

The GET status of ideas, trends, post-assist and post-chat also returns `service_left`: what the AI service still allows the whole site today (null: no daily limit). The page's own `daily_limit` and the service's allowance both apply.

## ingestion: imports (`apps/ingestion`)

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/api/v1/import/template` | signed in | The CSV template |
| POST | `/api/v1/import/csv` | signed in | Import posts and snapshots from CSV |
| POST | `/api/v1/import/linkedin-export` | signed in | Import LinkedIn's page export files (content, followers, visitors) |

## leads (`apps/leads`)

| Method | Path | Who | What |
|---|---|---|---|
| GET, POST | `/api/v1/leads` | signed in | The leads log; add a lead |
| PUT, DELETE | `/api/v1/leads/<lead_id>` | signed in | Edit or delete a lead |
| POST | `/api/v1/leads/<lead_id>/replied` | signed in | Mark that the team replied |

## news (`apps/news`)

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/api/v1/news/topics` | signed in | The News page's topics and the company's market label (null without target countries) |
| GET | `/api/v1/news?topic=&scope=` | signed in | Up to 60 articles for a topic, `scope` `world` (default) or `market` (the company's target countries); with each source's count, state and last update. Sources are asked only when their rules allow (see apps/news) |

## Planned (not built yet)

The routes for the LinkedIn Intelligence plan (dashboard summary, post curves, audience, insights, experiments, jobs,
ops) are listed in [design/system-architecture.md](design/system-architecture.md). They are added here when built.
