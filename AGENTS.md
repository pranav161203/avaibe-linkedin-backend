# AGENTS.md: how this backend is built and the rules for changing it

This file is the **single source of truth** for everyone who works on this repository: people and AI assistants
(Claude Code, Codex, Cursor, Gemini...). `CLAUDE.md` only imports it. If a rule changes, change it here.

Read sections 1 to 4 before your first change. They tell you what the project is, where every folder is and what it
is for, and which rules the build enforces. You should not need to read the code to find your way.

---

## 1. What this is

**avaibe LinkedIn Intelligence**: the Django REST API behind a web app that helps companies run their **LinkedIn
company pages**. It stores each page's posts, numbers and audience in our own PostgreSQL database (synced from
LinkedIn's Community Management API, or imported from LinkedIn export files), analyses what works, suggests what to
post next, helps write posts with AI (Claude, or a model on OpenRouter), and posts text, image, link and poll posts on the page when a person presses
**Post now**. Many companies use one installation; each only ever sees its own data.

The React frontend is a separate repository (`avaibe-linkedin-frontend`). It calls this API under `/api/v1/` through
Vercel, which forwards `/api/...` to Render.

| Doc | Read it when |
|---|---|
| [docs/README.md](docs/README.md) | You need the docs index or a term explained |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | You need the request flow, the layers, recipes and conventions in more detail |
| [docs/API_CONTRACT.md](docs/API_CONTRACT.md) | You add, change or remove an endpoint |
| [docs/DATA_MODEL.md](docs/DATA_MODEL.md) | You touch a model or a migration |
| [docs/auth.md](docs/auth.md) | You touch sign-in, tokens, sessions, roles, invitations or the team |
| [docs/SECURITY.md](docs/SECURITY.md) | You touch tokens, personal data, company scoping, cookies or limits |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | You touch hosting, settings, `render.yaml`, the Dockerfile or CI |
| [docs/MILESTONES.md](docs/MILESTONES.md) | You start a phase of the plan: what is done, what is next, the gates |
| [docs/DECISIONS.md](docs/DECISIONS.md) | You need to know why something is the way it is; add new decisions here |
| [docs/design/](docs/design/) | You build anything from the LinkedIn Intelligence plan (architecture, learning plan, feed model) |

## 2. Stack

| Area | Choice |
|---|---|
| Language and framework | Python 3.14, Django 6.1, Django REST Framework |
| Database | PostgreSQL on Neon (SQLite only for quick local tests) |
| Request validation | DRF serializers (`apps/<app>/serializers.py`) |
| AI | `apps/ai/llm.py` picks the service (AI_PROVIDER): Anthropic Claude (`apps/ai/claude.py`, the only module that uses the SDK) or OpenRouter (`apps/ai/openrouter.py`, plain HTTPS) |
| Email | Brevo's HTTPS API (`services/email/brevo.py`), or SMTP |
| Sign-in | Email + password with our own JWT cookies; Microsoft Entra ID (MSAL) |
| Hosting | Render (API, `render.yaml`), Vercel (frontend), Neon (database) |
| Lint | ruff (`pyproject.toml`) |

Don't add a major dependency or a new service without the product owner's approval.

## 3. Folder map: what every folder and file is for

```
avaibe-linkedin-backend/
├── AGENTS.md                 THIS FILE: structure and rules (single source of truth)
├── CLAUDE.md                 Claude Code entry point: imports AGENTS.md
├── README.md                 Quick start: install, run, test
├── manage.py                 Django CLI (defaults to config.settings.dev)
├── pyproject.toml            ruff settings
├── requirements.txt          Runtime dependencies, exact versions pinned (upgrade on purpose)
├── requirements-dev.txt      + test and lint tools (ruff, vulture...), pinned too
├── .env.example              Every environment variable, with comments (copy to .env; never commit .env)
├── Dockerfile                Production image (gunicorn, non-root, health check, migrate at start)
├── render.yaml               Render service definition (health check: /api/health)
├── .github/workflows/ci.yml  CI: ruff, check, migrations in sync, tests on PostgreSQL, prod start-up check
│
├── config/                   Django project wiring. No business logic
│   ├── settings/base.py      Shared settings (INSTALLED_APPS lists every app below, middleware, DRF, logging); values
│   │                         come from the environment
│   ├── settings/dev.py       Local development (DEBUG on, dev_tools installed)
│   ├── settings/test.py      `manage.py test` (SQLite unless TEST_DATABASE_URL is set)
│   ├── settings/prod.py      Production: refuses to start if a required value is missing; HSTS, nosniff, frame DENY
│   ├── urls.py               Root routes: /admin/, /api/v1/ (every app's urls.py), and 4 unversioned addresses
│   └── wsgi.py, asgi.py      Server entry points
│
├── apps/                     One registered Django app per domain area (apps/<x>/apps.py, label "<x>"; the module
│                             names follow docs/design/). Listed bottom to top: an app builds only on those above
│                             it in this list (section 4, App dependency order)
│   ├── linkedin_client/      THE single gateway to LinkedIn's HTTP API. Nothing else calls LinkedIn; imports no app
│   │   ├── community_api.py  Community Management API reader/writer (real API or the local mock), versioned header
│   │   ├── oauth.py          LinkedIn OAuth 2.0: consent address, code and refresh-token swaps
│   │   └── standardized.py   LinkedIn's fixed codes (company size)
│   ├── workspace/            The company's configuration: Settings sections and the market profile
│   │   ├── services/         settings_store.py (Settings sections per company), market.py (countries, time zone,
│   │   │                     currency, posting hours: saved values, else presets), calendar_data.py (each
│   │   │                     country's holidays and events)
│   │   └── views/settings.py, urls.py, serializers.py (the Settings section serializers)
│   ├── accounts/             People, sign-in and the company: users, passwords, sessions, invitations, sign-up,
│   │   │                     Microsoft, company details and the team
│   │   ├── auth/             Who is asking and what they may do: authentication.py (JWT cookie, IsSignedIn,
│   │   │                     @without_company), permissions.py (require_superadmin, check_account,
│   │   │                     allowed_account_ids), throttling.py (@throttled: limits on bursts of writes),
│   │   │                     cookies.py, client_ip.py (visitor IP behind proxies), middleware.py, admin_backend.py
│   │   ├── services/         tokens, signin, signups, sessions, invitations, resets, passwords, ratelimit, emails,
│   │   │                     companies, team, setup (first-steps checklist), account_deletion, addresses, names (re-exports AuthError from
│   │   │                     common/exceptions.py)
│   │   ├── microsoft.py      MSAL client for Microsoft Entra ID
│   │   ├── management/commands/  create_owner (first owner of an existing company), grant_staff (/admin access)
│   │   ├── views/            auth.py (/api/v1/auth/...; the Microsoft callback is in config/urls.py), company.py
│   │   │                     (/api/v1/company), team.py (/api/v1/team...)
│   │   └── urls.py, serializers.py (sign-in, sign-up, company, members, invitations)
│   ├── pages/                The LinkedIn company pages a company tracks (model `Account`), their audience and
│   │   │                     daily numbers
│   │   ├── services.py       follower_targets / resolve_targets: the countries, industries and seniorities a post can target
│   │   └── views/ (pages, audience), urls.py, serializers.py
│   ├── brand/                The Brand screen: the company knowledge base, each page's shared documents
│   │   │                     (checklist, competitors) and the company's content topics
│   │   ├── services/         knowledge.py (sources, chunks, search), account_docs.py (page documents), topics.py
│   │   │                     (suggest a topic and industry for a post from the company's topics)
│   │   └── views/ (knowledge, docs), urls.py, serializers.py
│   ├── analytics/            Numbers and analysis (no models of its own yet)
│   │   ├── services/         metrics.py (engagements, rates, shares), performance.py (posts as rows, labels),
│   │   │                     reports.py (overview, formats, best times, consistency), timing.py (best-time model),
│   │   │                     segments.py, similar.py (similar posts)
│   │   └── views.py, urls.py, serializers.py
│   ├── content/              What gets posted: posts and snapshots, the planner, the calendar
│   │   ├── services/         planner.py (queue: approve, files, Mark as posted), calendar.py
│   │   ├── serializers.py    Request serializers and the post / snapshot / planned-post response shapes
│   │   └── views/ (posts, planner, plan_import, calendar), urls.py
│   ├── ingestion/            Getting data in
│   │   ├── services/sync.py  Pull a connected page from LinkedIn into our tables (matches posts imported earlier)
│   │   ├── services/imports/ csv_import.py, linkedin_export.py (LinkedIn's export files), plan_excel.py (Excel plan)
│   │   └── views.py, urls.py  /api/v1/import/... (rows are checked with the content serializers)
│   ├── linkedin_connect/     Connecting a page to LinkedIn: OAuth, choosing the page, token refresh, API usage
│   │   ├── services/connection.py   connect, choose page, keep tokens fresh, run syncs in a background thread
│   │   ├── services/usage.py        count LinkedIn calls (SyncRun) against the daily budget; pause when over
│   │   ├── management/commands/linkedin_tokens.py  connect a page with tokens made in LinkedIn's developer portal
│   │   └── views.py, urls.py, serializers.py   (+ the LinkedIn OAuth callback, see config/urls.py)
│   ├── publishing/           services.py posts text, image (1 to 20), link and poll posts through LinkedIn's Posts API: Post now,
│   │                         and publish_due() for scheduled posts (the outside timer, POST /api/linkedin/scheduled)
│   ├── recommendations/      Suggestions: the rules that make them, the team's decisions (Implemented / Later / Not
│   │   │                     implemented) and tracking whether implemented ones worked (30 days before / after)
│   │   ├── services/         rules.py (rule-based suggestions), decisions.py, tracking.py
│   │   └── views.py, urls.py, serializers.py
│   ├── leads/                Leads and the sales pipeline: services.py, views.py, urls.py, serializers.py
│   ├── news/                 The News page: services.py merges the news sources by their rules (live RSS feeds kept
│   │                         in memory; news APIs stored in news_articles, asked again only when stale and within
│   │                         budget, see common/constants/news.py), views.py, urls.py, serializers.py
│   ├── ai/                   The AI features
│   │   ├── llm.py            THE AI gateway every feature calls: structured() answers, web_brief(), which service
│   │   │                     (AI_PROVIDER), configured(), model(), cost; Reply and Brief
│   │   ├── claude.py         Anthropic client (AI_PROVIDER=anthropic): structured calls, web search, pricing
│   │   ├── openrouter.py     OpenRouter client (AI_PROVIDER=openrouter): converts messages, thinking budget per feature
│   │   │                     (THINK_TOKENS), checks answers against the schema (trims, cleans leftovers, else one
│   │   │                     correction round), cost from OpenRouter's reply
│   │   ├── services/         ideas, trends, research, post_assist, chat, compare, usage (daily caps, AIRun),
│   │   │                     background.py (AI runs finish in a thread, a free model takes minutes; the page polls),
│   │   │                     context.py (company context and fill() placeholders for prompts), news_brief.py
│   │   │                     (research from the News page's sources when the AI service can't search the web)
│   │   └── views.py, urls.py, serializers.py
│   └── ops/                  Platform upkeep: views.py = GET /api/health (database reachable; ?whoami=1)
│
├── common/                   Shared by every app; imports no app, model or service code (tested)
│   ├── conf.py               App configuration from the environment (API keys, LinkedIn, Microsoft). The only
│   │                         place outside config/settings/ that reads os.environ
│   ├── constants/            Fixed values, each list once: posts, publishing, leads, accounts (SHOWN_KINDS), people,
│   │                         ai, linkedin, suggestions, markets (country and industry presets)
│   ├── params.py             validate(Serializer, request.data) -> 422 [{"loc", "msg"}]; int_param(), choice_param()
│   ├── serializer_fields.py  Shared DRF pieces: StrictSerializer (refuses unknown fields), EmailField, PasswordField,
│   │                         PersonNameField, PhoneField, LinkTokenField, LinkedInCompanyUrlField, SuggestionKeyField,
│   │                         LocalDateTimeField (in), IsoDateTimeField (out), RawTextField (str as sent),
│   │                         NullableTextField (str | None as sent), OptionalTextField (trimmed, blank -> None), choice()
│   ├── fields.py             The cleaning rules behind them (email, phone, LinkedIn link, names)
│   ├── audit.py              stamp(): fills created_by / updated_by from whoever is acting
│   ├── errors.py             fail(status, detail), the {"detail": ...} error shape, DRF exception handler
│   ├── exceptions.py         AuthError (apps/accounts/services re-exports it), AIError (the AI features); plain Python
│   ├── timeutil.py           UTC storage, the company's local time, posting slots
│   ├── crypto.py             Fernet encryption of LinkedIn tokens at rest
│   ├── middleware.py         X-Request-ID on every response and log line; one log line per API call
│   └── text.py               Small text helpers
│
├── services/                 Outside services that are not LinkedIn or AI
│   ├── email/                brevo.py (Django email backend over Brevo's HTTPS API), mail_domain.py (can the domain
│   │                         receive mail? DNS check)
│   └── news/                 News sources, each turning its answer into one Article shape (base.py): rss.py
│                             (publishers' feeds), newsdata.py, gnews.py, currents.py, apitube.py (keys in headers)
│
├── core/                     Database models and migrations ONLY: models/, migrations/, admin.py, apps.py (until
│                             phase 0b moves each model into its app)
│   ├── models/               accounts.py (Account, PageAudience, PageDaily, AccountDoc), posts.py (Post, Snapshot,
│   │                         PostAudience, Counter), publishing.py (PlannedPost), leads.py, linkedin.py
│   │                         (PageConnection, SyncRun, LinkedInName), ai.py (AIRun), news.py (NewsArticle, NewsFetch), knowledge.py, suggestions.py,
│   │                         users.py (User), companies.py, auth_tokens.py, base.py (Audited). All re-exported
│   │                         from core/models/__init__.py; import them as `from core.models import Post`
│   ├── migrations/           Every schema change, in order. Never edit one that has run in production
│   └── admin.py              The database screens (/admin), staff only
│
├── tests/                    All tests, one module per area (test_<area>.py); factories.py and auth_base.py hold
│                             the shared builders; test_architecture.py enforces the rules in section 4
├── dev_tools/                Development only, never installed in production (MOCK_LINKEDIN=1 or dev/test settings)
│   ├── mock_linkedin/        Local stand-in for LinkedIn's API with synthetic data (server, generator, urls)
│   └── management/commands/  seed_demo_linkedin, generate_mock_linkedin, compare_demo
└── docs/                     Specifications and guides (see docs/README.md); docs/design/ holds the plan
```

**Inside an app** the same names always mean the same thing:

| File | What goes in it |
|---|---|
| `apps.py` | The Django app config (label = folder name); the app is listed in `INSTALLED_APPS` |
| `urls.py` | The app's routes. Mounted under `/api/v1/` by `config/urls.py` |
| `views.py` or `views/` | Thin HTTP views: check access, validate input, call services, return a response |
| `serializers.py` | DRF serializers: what a request may contain (validated with `common.params.validate`) and the shape of responses |
| `services.py` or `services/` | Business logic. Takes plain values, returns plain data, raises its own errors |
| `claude.py`, `openrouter.py`, `microsoft.py`, `linkedin_client/` | The client for one outside API |

## 4. Rules the build enforces (tests/test_architecture.py)

Rules marked **tested** fail CI when broken. Fix the code, never loosen the test.

### Layers: imports only point down

```
views, urls                          HTTP only: the one layer that sees `request`
serializers                          what is accepted and returned; no business rules
services                             what the app does; raises its own errors, never HTTP ones
linkedin_client · ai.claude · ai.openrouter · accounts.microsoft · services/email, services/news     outside APIs; know nothing about our tables
core.models                          the database
common (conf, constants, params, errors, timeutil...)                 shared helpers, configuration, fixed values
```

- **Services never import views, urls or `apps.accounts.auth`** (**tested**) and never call `fail()`. When the user
  did something wrong, raise the service's own error (`AuthError`, `PlannerError`, `LeadError`, `AIError`,
  `PlanFileError`...) and let the view or `common/errors.py` turn it into a status.
- **Serializers never import views or urls** (**tested**).
- **Outside-API clients import no other app and no `core.models`** (**tested**): `apps/linkedin_client/`,
  `apps/ai/claude.py`, `apps/ai/openrouter.py`, `apps/accounts/microsoft.py`. `services/` (email) imports no app and no `core` (**tested**).
- **Only `apps/linkedin_client/` calls LinkedIn.** Only `apps/ai/claude.py` uses the Anthropic SDK; AI features call
  `apps/ai/llm.py`, never a service's client directly.
- **`common/` imports nothing from `apps`, `core` or `services`** (**tested**); `common/constants/` imports nothing
  else from `common` either (**tested**). Errors that several layers share live in `common/exceptions.py`.
- **`core/` imports nothing from `apps` or `services`** (**tested**).
- **Environment variables only in `common/conf.py`** and `config/` (**tested**).
- **Production code never imports `dev_tools`** (**tested**). Tests may.
- **No dead code** (**tested**, vulture): a function, class or method nothing uses fails the build. Delete it; git
  has the history. No commented-out code, no "kept for reference" files, no compatibility shims.
- **Removed features stay removed** (**tested**): profile publishing (`LinkedInConnection`, `OAuthState`, member
  posting), the plain-email sign-in log (`LoginAttempt`), the old FastAPI import (`import_legacy`).
- **No fixed market** (**tested**): a country, time zone, currency, industry or customer name is never written into
  the code. Read the company's market profile (`apps/workspace/services/market.py`); presets go in
  `common/constants/markets.py`; AI prompts use `context.fill()` placeholders. Only the presets and
  `apps/workspace/services/calendar_data.py` may name a country.

### App dependency order (tested)

Apps build on each other in one direction, bottom to top:

```
linkedin_client → workspace → accounts → pages → brand → analytics → content → ingestion
                → linkedin_connect → publishing → recommendations → leads → news → ai → ops
```

- An app's services, serializers and helpers import **only apps to their left** (**tested**:
  `test_apps_depend_downwards`, list `APP_ORDER`). `linkedin_client` imports no app at all.
- **Views, `urls.py` and management commands are the composition layer**: they may call any app's services and
  serializers. Put code that needs two apps in the higher app, or in the view.
- A new app must be added to `APP_ORDER` in `tests/test_architecture.py` and to the folder map above (**tested**).
- If a lower app needs something from a higher one, move that piece down; never import upwards.

### One place for each thing

- Fixed lists (formats, statuses, sources, roles, limits) live once in `common/constants/` and are imported from there.
- Shared request fields live once in `common/serializer_fields.py`.
- Before writing a helper, search for an existing one. If two copies appear, merge them.

## 5. API conventions

- **Every route the app calls is under `/api/v1/`.** Each app's `urls.py` is mounted there by `config/urls.py`. A
  breaking change to a response goes to a new version, not into v1.
- **Four addresses are not versioned**, because something outside this repo points at them: `GET /api/health`
  (Render's health check and the Docker HEALTHCHECK), `GET /api/auth/callback` (the redirect URI registered with
  Microsoft), `GET /api/linkedin/callback` (the redirect URL on LinkedIn's developer app) and
  `POST /api/linkedin/scheduled` (the scheduled-posting job on cron-job.org). Don't move them.
- **Paths have no trailing slash** (`APPEND_SLASH = False`): `/api/v1/accounts`, not `/api/v1/accounts/`.
- **Requests are validated with DRF serializers**: `data = validate(SomeSerializer, request.data)` from
  `common/params.py`. Invalid input → 422 with `{"detail": [{"loc": ["field"], "msg": "..."}]}`; the frontend shows the
  first `msg`. Pydantic is used only to check the AI service's structured JSON output, never for API input.
- **Errors** have one shape: `{"detail": "..."}` with the HTTP status. 422 for invalid input; 404 for things the person
  may not see (never 403 for those, so nobody can probe which pages exist).
- **Every endpoint checks access**: `check_account(...)` or a getter filtered by `allowed_account_ids(user)`;
  company setup (team, pages, settings) also calls `require_superadmin(user)`. Hiding a button is not access control.
  Check access **before** validating the body, so another company's id is a 404, not a 422. Every route that takes
  an id is swept with another company's ids by `tests/test_company_isolation.py` (**tested**): a new kind of id in a
  path must be added to its `b_ids()`.
- **People without a company** reach only views marked `@without_company()`; everything else answers 403.
- **Costly or sensitive writes are throttled**: put `@throttled("auth" | "ai" | "import")` above `@api_view`
  (`apps/accounts/auth/throttling.py`); a new scope needs a rate in `DEFAULT_THROTTLE_RATES`.
- **Times**: stored in UTC; dates, "today" and posting slots use the company's time zone (its market profile). A time
  sent without an offset is read as the company's local time (`LocalDateTimeField`).
- **LinkedIn and AI calls happen only when someone acts**, never on page load. Two exceptions: when the app opens,
  a page whose last sync is over 6 hours old is synced, and the scheduled-posting timer posts approved posts that are
  due. Every AI call is stored as an `AIRun` (tokens, cost) and counts toward the daily limit.
- **Logging**: `log = logging.getLogger(__name__)`. Never log tokens, keys, emails or other personal data.

## 6. Decisions that are not yours to change

Ask the product owner before touching any of these (history in [docs/DECISIONS.md](docs/DECISIONS.md)):

- **Company pages only.** No founder or personal profiles in features, endpoints or screens (`SHOWN_KINDS`).
- **Two roles:** one super admin per company ("Owner" on screen, `superadmin` in code) and admins. No other roles.
- **Posting: company pages only.** Since 2026-12-08 the app posts text, image, link and poll posts on a connected page
  (`apps/publishing/services.py`): with Post now, or, since 2026-12-09, by itself at the planned time when a person
  approved it that way ("Post automatically"). The host has no scheduler: an outside timer (cron-job.org) calls
  `POST /api/linkedin/scheduled` with `SCHEDULER_TOKEN`. A scheduled post is claimed before it is sent and tried once
  only, never retried; one more than 30 minutes late is not sent and is flagged for the team. Carousels and videos are
  posted by hand and marked as posted. Profile publishing was removed for good.
- **No fake sign-in, demo login or sample-data mode.**
- **Personal data:** link to people by `users.id`, never copy emails or names into other tables; hash emails and IP
  addresses used for limits; never log personal data, tokens or keys.

## 7. Where does new code go?

| I need to... | Put it in |
|---|---|
| Add an endpoint | a view in `apps/<app>/views.py` (or `views/<area>.py`), its route in `apps/<app>/urls.py`, a serializer in `apps/<app>/serializers.py`, the path in the frontend's `src/lib/api-config.ts`, a row in `docs/API_CONTRACT.md`, a test in `tests/test_<area>.py` |
| Add a new domain area | a new package `apps/<name>/` with `__init__.py`, `apps.py` (AppConfig, `label = "<name>"`), `urls.py`, `views.py`, `serializers.py`, `services.py`; add `"apps.<name>"` to `INSTALLED_APPS` in `config/settings/base.py`, mount `urls.py` in `config/urls.py` (`API_V1`), place it in `APP_ORDER` (tests/test_architecture.py) and in the folder map above |
| Add a management command | `apps/<app>/management/commands/<name>.py` in the app it belongs to |
| Add or change a table | `core/models/<area>.py` (until phase 0b), export it from `core/models/__init__.py`, `makemigrations`, update `docs/DATA_MODEL.md` |
| Calculate, decide, import, change state | a function in the app's `services` |
| Call LinkedIn | a method in `apps/linkedin_client/`, called from a service. Pin the API version (docs/linkedin-api-versions.md) |
| Call the AI service | a module in `apps/ai/services/` using `apps.ai.llm` (never `claude` or `openrouter` directly); record it as an `AIRun` |
| Send email | `django.core.mail` (Brevo backend in `services/email/brevo.py`) from a service |
| Add a fixed list of values | `common/constants/<topic>.py`; a serializer field for it with `choice(...)` |
| Check roles or page access | `require_superadmin()` / `check_account()` in the view |
| Let a person without a company use a view | `@without_company()` above `@api_view` (`apps/accounts/auth/authentication.py`) |
| Limit bursts on a costly endpoint | `@throttled("<scope>")` above `@api_view`; the rate in `DEFAULT_THROTTLE_RATES` |
| Read a new environment variable | `common/conf.py` (app values) or `config/settings/base.py` (Django settings), plus `.env.example` and `docs/DEPLOYMENT.md` |
| Add something only for local testing or demos | `dev_tools/` |

Recipes with code are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## 8. Database

- Every model change gets a migration with a clear name and a docstring saying why. Data changes followed by schema
  changes in one migration need `SET CONSTRAINTS ALL IMMEDIATE` on PostgreSQL.
- Models keep their explicit `db_table` names, so moving a model between apps (phase 0b) needs only state migrations
  (`SeparateDatabaseAndState`), never a table rename. Check with `sqlmigrate` that such a migration sends no SQL.
- Rehearse migrations on a copy of real data before pushing: the push runs them on the live database.
- The live database (Neon) holds real customers' data: list rows before deleting anything, never run demo seeds
  against it, never print its connection string.

## 9. Docs change with the code

A change that adds, removes or renames an endpoint, setting, table, folder or rule updates this file,
`docs/API_CONTRACT.md`, `docs/DATA_MODEL.md`, `docs/auth.md`, `README.md` or `.env.example` in the same commit. An
endpoint the frontend no longer calls is removed from both repositories.

## 10. Before saying it's done

```powershell
.\.venv\Scripts\ruff check .
.\.venv\Scripts\python manage.py check
.\.venv\Scripts\python manage.py makemigrations --check --dry-run
.\.venv\Scripts\python manage.py test tests                 # SQLite, includes the structure and dead-code checks
# and on PostgreSQL, as CI does: $env:TEST_DATABASE_URL = "postgresql://...localhost:5432/avaibe_ci_check"
```

Commit and push only when asked. Pushing the backend redeploys the live API (Render) and runs its migrations. A
change to API paths must be deployed together with the frontend.
