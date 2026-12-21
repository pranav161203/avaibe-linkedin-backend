# avaibe · LinkedIn Intelligence (backend)

The Django REST API behind a web app that helps companies grow **relevant reach** on their LinkedIn **company
pages**: it keeps each page's posts, numbers and audience in our own database, shows what works, suggests what to post
next, helps write posts with AI (Claude or a free OpenRouter model), runs a publishing queue with approval and **Post now**, and logs leads.

The screens are in the separate **avaibe-linkedin-frontend** repository. It calls this API under `/api/v1/`.

**Before changing anything, read [AGENTS.md](AGENTS.md)**: the folder map, the rules the build enforces and where new
code goes. The docs index is [docs/README.md](docs/README.md).

| Part | Stack |
|---|---|
| This repo | Python 3.14 · Django 6.1 · Django REST Framework · PostgreSQL (Neon) · Claude or OpenRouter · Brevo |
| Frontend | React · Vite · Tailwind v4 · shadcn/ui · React Query |
| Hosting | Render (API) · Vercel (frontend) · Neon (database) |

## Quick start (Windows)

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt       # runtime + lint + dead-code check
copy .env.example .env                                    # fill in DATABASE_URL and DJANGO_SECRET_KEY at least
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py runserver 127.0.0.1:8002
```

Then run the frontend (`npm install`, `npm run dev`; it forwards `/api` to port 8002) and **create an account**.
Without a mail server, local development shows the confirmation link on screen.

A local PostgreSQL database is the closest match to production:
`& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -c "CREATE DATABASE avaibe_dev;"` and point
`DATABASE_URL` at it.

## Commands

| What | Command |
|---|---|
| API (dev settings) | `.\.venv\Scripts\python manage.py runserver 127.0.0.1:8002` |
| Tests (SQLite; never touches your `.env` database) | `.\.venv\Scripts\python manage.py test tests` |
| Lint (same as CI) | `.\.venv\Scripts\ruff check .` |
| Migrations after a model change | `.\.venv\Scripts\python manage.py makemigrations` then `migrate` |
| First owner for an existing company | `.\.venv\Scripts\python manage.py create_owner --company <slug> --email you@company.com --name "First Last"` |
| Database screens (/admin) for an account | `.\.venv\Scripts\python manage.py grant_staff you@company.com` |
| Connect a page with tokens made in LinkedIn's portal | `.\.venv\Scripts\python manage.py linkedin_tokens` |
| Mock LinkedIn API + demo page (development only) | `$env:MOCK_LINKEDIN="1"` before `runserver`, then `manage.py seed_demo_linkedin`. To try Connect against the mock, set `LINKEDIN_AUTH_BASE` to the mock's address, any `LINKEDIN_CLIENT_ID`/`SECRET`, and a `TOKEN_ENCRYPTION_KEY` (see `.env.example`) |

## Docs

| Topic | File |
|---|---|
| Rules, folder map, where code goes | [AGENTS.md](AGENTS.md) |
| Docs index and glossary | [docs/README.md](docs/README.md) |
| Architecture, recipes, conventions | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Every endpoint | [docs/API_CONTRACT.md](docs/API_CONTRACT.md) |
| Tables | [docs/DATA_MODEL.md](docs/DATA_MODEL.md) |
| Sign-in, roles, tokens | [docs/auth.md](docs/auth.md) |
| Hosting and settings | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) |
| What's done and what's next | [docs/MILESTONES.md](docs/MILESTONES.md) |
| The LinkedIn Intelligence plan | [docs/design/](docs/design/) |
