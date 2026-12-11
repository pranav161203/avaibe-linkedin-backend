# Security

How accounts, company data, tokens and personal data are protected. Sign-in in full detail is in [auth.md](auth.md).
Read this before touching sign-in, company scoping, LinkedIn tokens, uploads, limits or Claude calls.

## Accounts and sessions

- **Passwords**: Argon2id hashes, Django's validators plus letters-and-numbers. Never logged or returned.
- **Tokens**: a short-lived access token (JWT, 15 minutes) and a rotating refresh token (stored only as a hash; reuse
  of a used one ends the session). Each sign-in is an `AuthSession`; ending it works at once.
- **Cookies**: `avaibe_access` (httpOnly, SameSite=Lax, path `/`) and `avaibe_refresh` (httpOnly, SameSite=Lax, path
  `/api/v1/auth/` only). `Secure` in production (`COOKIE_SECURE`). Writes need the CSRF header.
- **Limits on attempts**: 5 wrong passwords for one email lock it for 15 minutes; limits per network (IP) for failed
  sign-ins, reset requests and sign-ups. Emails and IPs are stored only as keyed HMAC hashes (`RateEvent`).
- **Limits on bursts** (DRF throttling, `apps/accounts/auth/throttling.py`): views marked `@throttled("<scope>")`
  allow a number of writes per minute, set in `DEFAULT_THROTTLE_RATES` (`config/settings/base.py`): `auth` 20 per
  network for sign-in, sign-up and password reset; `ai` 20 per person for Claude calls; `import` 10 per person for
  file imports. Over it: 429 "Too many requests. Try again in N seconds." Reads are never limited. The counts are in
  each server process's memory, so they stop bursts; the lasting limits are the ones above, the daily AI caps and
  the LinkedIn budget.
- **Manual LinkedIn sync**: at most once an hour per page (`MANUAL_SYNC_EVERY`), counting automatic syncs, so the Sync
  button can't use up the day's LinkedIn calls; a failed sync can be retried at once. Too soon: 429.
- **Single-use links** (invitation, password reset, sign-up confirmation) are stored as hashes and expire.
- **Microsoft sign-in** uses state, nonce and PKCE (`AuthFlow`).
- **/admin** (database screens): staff only (`grant_staff`), with the app's lockout (`admin_backend.py`).

## Company scoping (tenant isolation)

- Every page (`Account`) and knowledge source belongs to a company (`NOT NULL`). A person belongs to at most one.
- Every endpoint filters by the person's company: `allowed_account_ids(user)`, `check_account(...)`; company setup
  also needs `require_superadmin(user)`. Hiding a button is not access control.
- Another company's page is a **404**, never a 403, so nobody can probe which pages exist.
- **Tested for every route**: `tests/test_company_isolation.py` finds every `/api/v1/` route that takes an id, calls
  each method as company A with company B's ids, expects 404 and checks B's rows are unchanged. A new route is
  covered as soon as it exists; one with an id the test doesn't know fails until the id is added.
- **People without a company** (they skipped that step of sign-up) reach only the views marked
  `@without_company()` (`apps/accounts/auth/authentication.py`), not a list of URL prefixes. Everything else answers
  403 "Add your company first".

## LinkedIn and other outside services

- **LinkedIn tokens** are encrypted at rest with Fernet (`common/crypto.py`, key `TOKEN_ENCRYPTION_KEY` in the
  environment) and never reach the frontend. Changing the key means connecting the pages again.
- The LinkedIn OAuth **state** is single use, tied to the owner who started, and expires after 10 minutes.
- Only `apps/linkedin_client` calls LinkedIn; only `apps/ai/claude.py` uses the Anthropic SDK. Keys live only in the
  environment (`common/conf.py`).
- **Claude**: prompts never contain personal data; every call is logged as an `AIRun` with cost and counts toward a
  daily limit per company.

## Personal data

- People are linked by `users.id`, never by copied emails or names.
- Leads hold business facts only, no personal details.
- Confirmed sign-ups keep no personal details; unconfirmed ones are deleted a day after their link expires.
- No personal data, tokens or keys in logs or error reports. Every log line carries a request ID instead.

## Production settings (`config/settings/prod.py`)

- Refuses to start without `DJANGO_SECRET_KEY`, `DATABASE_URL`, `ALLOWED_HOSTS`, `FRONTEND_URL` (https) and a way to
  send email.
- `DEBUG = False`; secure session and CSRF cookies.
- **HSTS on by default** (1 year, subdomains not included; `SECURE_HSTS_SECONDS=0` turns it off),
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`.
- Runs as a non-root user in the Docker image.

## Known limits

- **IP limits behind proxies**: the visitor's address is read from the headers Vercel and Render add
  (`TRUSTED_PROXY_COUNT`). Someone calling the Render address directly can fake it; the per-email lockout still
  applies. Closing this needs a secret shared between Vercel and Render ([DEPLOYMENT.md](DEPLOYMENT.md)).
- **LinkedIn's API terms**: how long each kind of data may be stored, especially member data from comments and
  reactions, must be checked before Phase 1 stores them (see [design/system-architecture.md](design/system-architecture.md)).
