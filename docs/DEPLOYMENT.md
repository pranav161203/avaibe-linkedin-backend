# Deployment: GitHub → Neon + Render + Vercel

The hosted app runs with **real accounts**: people create an account, confirm their email, add their company and
invite colleagues. There is no demo sign-in and no sample-data mode. The design of sign-in, tokens, roles and the
tables is in [auth.md](auth.md).

| Part | Host | What runs there |
|---|---|---|
| Code | GitHub, two **private** repositories | **avaibe-linkedin-backend** (this one: Django API) and **avaibe-linkedin-frontend** (React screens) |
| Database | Neon (PostgreSQL) | all data |
| API | Render (web service) | this repository (`render.yaml`) |
| Screens | Vercel | the frontend repository (`vercel.json`) |
| Email | Brevo, an email-sending service (its API over HTTPS) | sign-up confirmation, invitations, password reset |

Vercel forwards `/api/...` to Render, so the browser only ever talks to the Vercel address (one site: cookies and
the CSRF check work without cross-site settings). The app's routes are under `/api/v1/`; `/api/health`,
`/api/auth/callback`, `/api/linkedin/callback` and `/api/linkedin/scheduled` stay unversioned because Render, Microsoft,
LinkedIn and cron-job.org point at them.

## 1. Settings on Render

`render.yaml` creates the service. These values are typed into Render's dashboard (**Environment**), never
committed. **The API refuses to start if any required one is missing**, so a half-configured deploy can't go live.

| Setting | Required | Value |
|---|---|---|
| `DATABASE_URL` | yes | Neon → Connect → the `postgresql://…?sslmode=require` string |
| `FRONTEND_URL` | yes | the Vercel address, e.g. `https://avaibe-linkedin-frontend.vercel.app` (must be `https://`). Every link in an email opens this address |
| `CORS_ORIGINS` | yes | the same Vercel address (also used for the CSRF check) |
| `BREVO_API_KEY` | yes | Brevo → SMTP & API → **API keys** → generate. The app sends email through Brevo's API over HTTPS (Render's free plan blocks the SMTP ports) |
| `DEFAULT_FROM_EMAIL` | yes | e.g. `AVAIBE <you@gmail.com>`: a sender verified in Brevo (see Email below) |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | | SMTP instead of Brevo's API: only works on a paid Render plan. Ignored while `BREVO_API_KEY` is set |
| `DJANGO_SECRET_KEY` | set by Render | generated once; changing it signs everyone out |
| `ALLOWED_HOSTS`, `COOKIE_SECURE`, `BEHIND_PROXY`, `TRUSTED_PROXY_COUNT` | set by `render.yaml` | leave as they are |

LinkedIn connection (Settings → General → Connect): `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET` (the developer app's
Auth tab) and `TOKEN_ENCRYPTION_KEY` (a Fernet key, see `.env.example`; keep a copy: changing it means connecting the
pages again). The developer app's redirect URLs must include `FRONTEND_URL` + `/api/linkedin/callback`. Without all
three, the Connect button doesn't show.

Scheduled posting: the hosting has no scheduler, so an outside timer calls the API every 5 minutes to post what is
due. Without it, posts approved with "Post automatically" don't go out: 30 minutes after their time they show as due,
with the reason, for someone to post by hand.
1. Make a random value: `.\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(32))"` and set it as
   `SCHEDULER_TOKEN` on Render.
2. On [cron-job.org](https://cron-job.org) (free account), create a job: URL
   `https://<the API's Render address>/api/linkedin/scheduled`, every 5 minutes, request method **POST**, and under
   Advanced → Headers add `Authorization` = `Bearer <the same value>`.
3. Run it once with **Test run**: the answer is `{"posted": 0, "failed": 0, "missed": 0}`. A 403 means the token
   doesn't match.

The calls also keep the free Render service awake, so the first visit of the day doesn't wait for it to start.

Optional, for the AI features: `AI_PROVIDER` (`anthropic`, the default, or `openrouter`). With `anthropic`:
`ANTHROPIC_API_KEY` (and `CLAUDE_MODEL`). With `openrouter`: `AI_API_KEY` and `AI_MODEL` (a model that supports structured
outputs; a `:free` model costs nothing but allows about 50 requests a day across the whole site, and Trends and chat
research then read the News page's sources instead of searching the web). `AI_DAILY_REQUESTS` overrides that daily
allowance for the "left today" counts (e.g. 1000 once the OpenRouter account has bought $10 of credits).

**HSTS is on by default** in production (`SECURE_HSTS_SECONDS` = 1 year, subdomains not included), with
`X-Content-Type-Options: nosniff` and `X-Frame-Options: DENY`. Browsers remember HSTS for a year: set
`SECURE_HSTS_SECONDS=0` on Render only if the site must be reachable over plain HTTP.

### Email

Render's free plan blocks outgoing SMTP (ports 25, 465 and 587, since September 2025), so the app sends through
**Brevo**'s API over HTTPS instead. Brevo's free plan allows 300 emails a day, far above this app's volume.

1. Create a Brevo account (brevo.com).
2. **Senders, domains & dedicated IPs → Senders → Add a sender**: the address emails come from, then confirm it
   from the email Brevo sends to it. That address goes into `DEFAULT_FROM_EMAIL`.
3. **SMTP & API → API keys → Generate a new API key**, and put it into Render as `BREVO_API_KEY`. It is a password:
   don't paste it into chat, email or code.
4. Save in Render; the API restarts with the new settings.

**For the final setup, send from avaibe.com:** add avaibe.com under **Domains** in Brevo and have whoever manages
the domain add the DNS records Brevo shows (DKIM, SPF). avaibe.com's DMARC policy quarantines unauthenticated mail,
so sending as @avaibe.com without those records lands in spam. A Gmail sender works for testing but is more likely to
land in spam too.

**Why not AVAIBE's Microsoft 365 mailbox:** Microsoft is retiring password sign-in for SMTP. It is switched off by
default for existing organisations at the end of December 2026 (an admin can switch it back on for a while) and
removed completely later, with the date to be announced in the second half of 2027. The app's emails would stop
working then.

## 2. Database (Neon)

1. neon.tech → **New project** (region: AWS Europe (Frankfurt), close to Render's).
2. **Connect** → copy the connection string. It is a password: don't paste it into chat, email or code.

Tables are created and updated automatically: Render runs `migrate` every time the API starts.

## 3. API (Render)

1. render.com → **New → Blueprint** → choose **avaibe-linkedin-backend**. It reads `render.yaml`.
2. Fill in the settings from section 1.
3. Wait for "Live", then open `https://<service>.onrender.com/api/health`: it should show `{"status": "ok"}`.
   If Render named the service differently than `avaibe-linkedin-demo`, change the address in the frontend
   repository's `vercel.json`, commit and push.

## 4. Screens (Vercel)

1. vercel.com → **Add New → Project** → choose **avaibe-linkedin-frontend**. Framework: Vite (detected).
2. Deploy. No environment variables are needed.

## 5. Check the live site (10 minutes)

1. `https://<vercel address>/api/health` shows `{"status": "ok"}`.
2. `https://<vercel address>/api/health?whoami=1` shows `"your_ip"`: it must be **your own public IP** (compare with
   any "what is my IP" site). If it shows an address that isn't yours, the limits per network would treat every
   visitor as one: `forwarded_for` lists the path, and `TRUSTED_PROXY_COUNT` on Render must be the visitor's position from the
   right (4 today: visitor, Vercel, Cloudflare, Render) and check again.
3. **Create an account** with a real mailbox: the confirmation email arrives, its link opens the live site (not
   `localhost`), and you land on "Welcome, <name>".
4. Add the company, then Settings → Team → invite a second mailbox: the invitation arrives and its link works.
5. Sign out → **Forgot password?** → the reset email arrives and the new password works.

## 6. The first owner

Whoever creates an account and adds a company is that company's Owner. To give an existing company that has no owner
its first one (for example data loaded before sign-up existed), run on the laptop, against the hosted database:

```powershell
# in this repository's folder, with DATABASE_URL=postgresql://... in .env.deploy (ignored by git)
$env:DATABASE_URL = (Get-Content .env.deploy | Where-Object { $_ -match '^DATABASE_URL=' }).Substring(13)
.\.venv\Scripts\python.exe manage.py create_owner --company <slug> --email you@avaibe.com --name "First Last"
Remove-Item Env:DATABASE_URL
```

It asks for the password. `manage.py grant_staff <email>` opens the database screens (`/admin`) for an account.

## Known limitations

- **Render free plan** sleeps after ~15 minutes idle: the first visit after a pause takes 30–60 seconds. A paid plan
  removes this.
- **Limits per network** (failed sign-ins, reset requests, sign-ups per IP address) read the visitor's address from
  the headers Vercel and Render add. Someone calling the Render address directly instead of the Vercel one can make up
  that address and avoid these limits; the lock per email (5 wrong passwords → 15 minutes) still applies to them.
  Closing this needs a secret shared between Vercel and Render (a small Vercel function in front of the API, or a
  custom domain behind Cloudflare), which can only be tested once deployed.
- **Vercel's free (Hobby) plan** is meant for personal, non-commercial use: a company product needs the Pro plan.

## Deploying the /api/v1 change (2026-12-11, one time)

This release moves every app route from `/api/...` to `/api/v1/...`. Old screens calling old paths get 404s.

1. Merge and push the backend and the frontend (`api-v1` branch) **together**, in the same few minutes: backend
   first, then the frontend right after. Between the two, open screens show errors until reloaded.
2. The refresh cookie's path changed from `/api/auth/` to `/api/v1/auth/`, so the old refresh cookie is no longer
   sent: **everyone signs in once** after the deploy. Nothing else is lost.
3. Nothing changes on Render's health check, Microsoft's redirect URI, LinkedIn's redirect URL or the cron-job.org
   job for scheduled posting: those addresses are unversioned.

## Updating later

Commit and push the repository that changed: Render redeploys on pushes to the backend repository, Vercel on pushes
to the frontend repository. A change that needs both is pushed to both, backend first, so a new screen never calls an
API that isn't live yet.

Database changes ship as migrations and run on the hosted database when Render starts the new version. Rehearse a
migration on a copy of real data before pushing ([ARCHITECTURE.md](ARCHITECTURE.md), "Recipe: a model change").

The demo data (`manage.py seed_demo_linkedin`, synthetic data from the local mock LinkedIn API) is for development
only: never run it against the hosted database.
