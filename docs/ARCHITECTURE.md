# Architecture

How the backend is put together, how a request flows through it, and step-by-step recipes. The folder map and the
rules the build enforces are in [AGENTS.md](../AGENTS.md); this file adds the detail behind them. The plan we are
building toward is in [design/system-architecture.md](design/system-architecture.md).

## The parts

```
Browser (React on Vercel) ──/api/...──▶ Vercel proxy ──▶ Django on Render (gunicorn) ──▶ PostgreSQL on Neon
                                                              │
                                                              ├──▶ LinkedIn Community Management API (apps/linkedin_client)
                                                              ├──▶ AI: Anthropic Claude or OpenRouter (apps/ai/llm.py)
                                                              ├──▶ Microsoft Entra ID (apps/accounts/microsoft.py)
                                                              └──▶ Brevo email (services/email/brevo.py)
```

The browser only ever talks to the Vercel address, so cookies and the CSRF check need no cross-site settings.

Today the web process also runs LinkedIn syncs, in a background thread started after connecting, on "Sync now", and
when the app opens and the last sync is over 6 hours old (the host has no scheduler). Phase 1 of the plan moves every
LinkedIn and Claude call into a separate worker with a PostgreSQL-backed job queue (see
[MILESTONES.md](MILESTONES.md)).

## How a request flows

1. `config/urls.py` sends `/api/v1/...` to the matching `apps/<app>/urls.py`.
2. DRF authenticates the `avaibe_access` cookie (`apps/accounts/auth/authentication.py`) and requires a signed-in
   person by default (`IsSignedIn`). `SettingsCompanyMiddleware` sets which company's settings apply for the request.
3. The **view** checks access (`check_account`, `require_superadmin`, `allowed_account_ids`), validates the body with
   `common.params.validate(Serializer, request.data)`, and calls one or more **services**.
4. The **service** does the work with `core.models` and, when needed, an outside-API client. It raises its own error
   when the user did something wrong (`AuthError`, `PlannerError`, `LeadError`, `AIError`...).
5. The view returns the result (an output serializer or plain data). `common/errors.py` turns `fail()` calls,
   `AuthError` (`common/exceptions.py`) and DRF errors into `{"detail": ...}` with the right status.
6. `common/middleware.py` adds `X-Request-ID` and writes one log line per call.

## Layers

```
views, urls                    HTTP: the only layer that sees `request`
serializers                    what is accepted and returned (DRF)
services                       business logic; raises its own errors, never HTTP ones
outside-API clients            apps/linkedin_client, apps/ai/claude.py, apps/ai/openrouter.py, apps/accounts/microsoft.py, services/email
core.models                    the database
common                         conf, constants, params, errors, exceptions, timeutil, crypto, text
```

Imports only point down. `tests/test_architecture.py` checks the rules listed in AGENTS.md section 4.

What this means in practice:

- **Views stay thin.** Loops over rows, state changes, parsing and calculations belong in a service. Pattern:
  `apps/content/views/planner.py` and `apps/content/services/planner.py`.
- **Services are plain Python.** They take model instances and plain values, return plain data, and never see
  `request` or call `fail()`. That keeps them usable from a job worker later.
- **Clients know nothing about our tables.** A sync service reads from `apps/linkedin_client` and writes models;
  the client only speaks HTTP.
- **Fixed values live in `common/constants/`.** Serializers turn them into fields with `choice(...)`
  (`common/serializer_fields.py`).

## Recipe: a new endpoint

Example: `POST /api/v1/posts/<id>/summary`.

1. **Service** (`apps/content/services/<area>.py`): the logic, taking plain values and returning plain data.
   ```python
   def post_summary(post: Post, length: str) -> dict: ...
   ```
2. **Serializer** (`apps/content/serializers.py`):
   ```python
   class SummarySerializer(serializers.Serializer):
       length = choice(["short", "long"], default="short")
   ```
3. **View** (`apps/content/views/posts.py`):
   ```python
   @api_view(["POST"])
   def post_summary(request, post_id: int):
       post = _get_post(post_id, request.user)            # 404 if the post's page isn't the person's company's
       data = validate(SummarySerializer, request.data)   # 422 with field errors if invalid
       return Response(summaries.post_summary(post, data["length"]))
   ```
   Company setup (team, pages, settings) also calls `require_superadmin(request.user)` first.
4. **Route** in `apps/content/urls.py`: `path("posts/<int:post_id>/summary", posts.post_summary)`.
5. **Frontend**: the path in `src/lib/api-config.ts` (without `/api/v1`; the client adds it).
6. **Test** in `tests/test_<area>.py`: make pages with `make_account(...)` and call `/api/v1/...` inside
   `with as_owner():` (`tests/factories.py`), or sign a real person in with `sign_in(APIClient(), user)`.
7. **Docs**: a row in [API_CONTRACT.md](API_CONTRACT.md).

## Recipe: a new app

1. `apps/<name>/__init__.py`, `apps.py` (`class <Name>Config(AppConfig): name = "apps.<name>"; label = "<name>"`),
   `urls.py`, `views.py`, `serializers.py`, `services.py`.
2. Add `"apps.<name>"` to `INSTALLED_APPS` (`config/settings/base.py`) and its `urls.py` to `API_V1` in
   `config/urls.py`.
3. Add it to the folder map in AGENTS.md and, if it needs layer rules of its own, to `tests/test_architecture.py`.

## Recipe: a model change

1. Edit or add the model in `core/models/<area>.py` (export new ones from `core/models/__init__.py`). Set `db_table`.
2. `.\.venv\Scripts\python manage.py makemigrations`, then read the generated file. Name it for what changes
   (`0049_add_post_curve`) and give it a docstring saying why.
3. A migration that changes data and then alters a table in the same run calls
   `schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")` on PostgreSQL, or PostgreSQL refuses with "pending
   trigger events".
4. Rehearse it on a copy of real data before pushing: restore a dump into a scratch database, run `migrate`, check.
   Pushing runs the migration on the live database at deploy.
5. CI fails if a model change has no migration (`makemigrations --check`). Update [DATA_MODEL.md](DATA_MODEL.md).

## Recipe: moving a model into its app (phase 0b)

1. Move the class to `apps/<app>/models.py`, keeping `db_table`.
2. In the new app, a migration with `SeparateDatabaseAndState(state_operations=[CreateModel(...)])`; in `core`, one
   with `SeparateDatabaseAndState(state_operations=[DeleteModel(...)])`. Foreign keys from other models are altered in
   state only.
3. `sqlmigrate` each new migration: it must print no SQL.
4. The custom user model (`core.User`) is the hardest: `AUTH_USER_MODEL` and the `django_migrations` /
   `django_content_type` rows must move with it. Rehearse on a copy of the Neon data first.

## Conventions

- **Market**: nothing assumes a country, industry or customer. `market.profile()` resolves the company's market
  (saved values, then presets); analytics, wording and Claude prompts (`ai/services/context.fill()`) read it.
- **Time**: store UTC; dates, "today" and posting slots use the company's time zone and posting hours, set per request
  by `market.use_company()` (`common/timeutil.py`). API fields say `_local`, never a country.
- **Secrets** only in the environment or `.env` (never committed). New variables go in `.env.example` with a comment.
- **Tests replace outside APIs** with `mock.patch` on the module function (e.g. `apps.ai.llm.configured`). Tests
  never call real LinkedIn, Microsoft, Anthropic or OpenRouter. `dev_tools/mock_linkedin` is a local LinkedIn stand-in.
- **LinkedIn API version**: pinned in one place; how to upgrade is in [linkedin-api-versions.md](linkedin-api-versions.md).

## Running and checking

```powershell
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\python manage.py runserver 127.0.0.1:8002     # dev settings
.\.venv\Scripts\python manage.py test tests                   # test settings (SQLite), includes the structure tests
.\.venv\Scripts\ruff check .                                  # lint (CI runs the same); --fix sorts imports
```

Before pushing, also run the tests on PostgreSQL (CI does): set `TEST_DATABASE_URL` to a throwaway local database,
e.g. `postgresql://postgres:<password>@localhost:5432/avaibe_ci_check`.

CI (`.github/workflows/ci.yml`) runs on every pull request and push to main: ruff, `manage.py check`, migrations in
sync, the tests on PostgreSQL (with the structure and dead-code checks), and a start-up check of the production
settings.
