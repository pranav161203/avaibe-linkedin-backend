# Sign-in, companies and tokens: schema design

How people sign in, how companies are kept apart, and how the tables relate.

- Models: `core/models/{users,companies,auth_tokens,base}.py`
- Logic: `apps/accounts/services/` (no HTTP), `apps/workspace/services/settings_store.py`
- HTTP: `apps/accounts/auth/` (authentication, permissions, cookies), `apps/accounts/views/` (auth.py: sign-in; company.py, team.py), `apps/workspace/views/settings.py`; routes under `/api/v1/`
- Tests: `tests/test_auth_*.py` (roles, sign-in, sign-up, invitations, password reset, account deletion; shared set-up in `auth_base.py`), `tests/test_company_settings.py`
- Migrations: `0022` to `0038` (listed at the end)

**Two roles per company.** Each company has exactly one **super admin** (`companies.super_admin_id`, shown as "Owner" in
the app) and any number of **admins** (everyone else in the company). A person belongs to at most one company: none right after
sign-up if they skipped the company step. There is no sign-in-free or demo mode: every request needs a real account.

| | Admin | Super admin |
|---|---|---|
| Posts, publishing, data, suggestions, leads, knowledge, AI | yes | yes |
| Invite and remove admins | | yes |
| Add LinkedIn company pages | | yes |
| Company details and settings (brand kit, audience, performance rules, default page) | | yes |
| Transfer ownership to an admin (then becomes an admin) | | yes |

API shape of a company's team (`GET /api/v1/team`): `{"company_id": 1, "super_admin_id": 32, "admin_ids": [10, 15, 20], ...}`.
The super admin is a single id; admins are a list.

## 1. Table groups

The tables fall into three groups, kept apart on purpose:

| Group | Tables | Holds |
|---|---|---|
| Identity | `users`, `companies` | Who people are and which company they belong to |
| Sign-in state | `auth_sessions`, `auth_refresh_tokens`, `auth_invitations`, `auth_signup_requests`, `auth_password_resets`, `auth_rate_events`, `auth_flows` | Sessions, tokens, links, counted attempts (hashed). These tables describe no one: they only point at `users.id` |
| Company data | `company_settings`, `accounts` (and through it posts, leads...), `knowledge_sources` | Each row belongs to one company, directly or through its account |

Tokens never sit in `users` or `companies`. Removing a token table would not change who anyone is or which company they
belong to.

## 2. Relations

```
companies ─┬─< users                    users.company_id            (null = no company yet)
           ├── super_admin_id ─────────> users.id   (one per company, unique, PROTECT)
           ├─< accounts ─< posts, leads… accounts.company_id
           ├─< knowledge_sources        knowledge_sources.company_id
           ├─< company_settings         company_settings.company_id (one row per section)
           ├─< auth_invitations         auth_invitations.company_id (required)
           └── default_account_id ────> accounts.id

users ─┬─< auth_sessions ─< auth_refresh_tokens
       ├─< auth_password_resets
       └── created_by / updated_by <── users, companies, company_settings, knowledge_sources
           updated_by <── account_docs;  created_by <── ai_runs;  decided_by <── suggestion_decisions
           decided_by / verdict_by <── suggestion_records
           invited_by / accepted_user_id <── auth_invitations
```

- Every relation is a foreign key on `id`, never a copied email or name. Changing someone's email breaks nothing.
- Deleting a user keeps the rows they created: `created_by` / `updated_by` become NULL (`SET NULL`). Their sessions,
  refresh tokens and reset links are deleted with them (`CASCADE`).
- A company that still has users or accounts can't be deleted (`PROTECT`): suspend it instead (`is_active = false`).
  Deleting an empty company removes its settings and invitations (`CASCADE`).

## 3. Identity

### `users`

| Column | Type | Notes |
|---|---|---|
| `id` | bigint PK | |
| `email` | varchar(320), unique | Stored lowercase |
| `first_name`, `last_name` | varchar(100) | The name, stored once. The app shows "First Last" (`User.name`, not a column) |
| `date_of_birth` | date, null | From sign-up; at least 16 years old |
| `gender` | varchar(20) | `female` / `male` / `custom` (blank for people who joined before these details were asked) |
| `gender_custom` | varchar(50) | Optional text when `gender = custom` |
| `phone` | varchar(20) | Mobile number in international format (`+971501234567`). Stored, not verified (no SMS) |
| `password` | varchar(128) | Argon2id hash with its own salt (`argon2$argon2id$v=19$...`). Starts with `!` = no password (Microsoft only) |
| `company_id` | FK → `companies.id`, null, PROTECT | Null until the person adds a company or accepts an invitation, and after being removed from one |
| `is_active` | bool | Off = signed out on the next request and can't sign in |
| `is_staff` | bool | Platform staff who may open the database screens (`/admin`). Not a role in the app; set only with `manage.py grant_staff <email>` |
| `last_login` | timestamptz, null | |
| `created_at`, `updated_at` | timestamptz | |
| `created_by`, `updated_by` | FK → `users.id`, null, SET NULL | `created_by` = who invited them, or themselves after "Create an account" |

There is no `role` column. A person's role is read from their company: `superadmin` if `companies.super_admin_id` is
their id, `admin` for anyone else in the company, and none without a company. Storing it once means there can never be two super admins, none, or a mismatch.

### `companies`

| Column | Type | Notes |
|---|---|---|
| `id` | bigint PK | |
| `name` | varchar(200) | Not unique: two companies may share a name (the slug tells them apart) |
| `slug` | varchar(60), unique | Stable handle, e.g. `avaibe` |
| `website` | varchar(300), null | |
| `country` | varchar(2) | ISO 3166-1 code, default `AE` |
| `industry` | varchar(120), null | |
| `is_active` | bool | Off (suspended, by staff in `/admin`) = everyone in it is signed out at once; data is kept |
| `super_admin_id` | FK → `users.id`, unique, null, PROTECT | The company's one super admin. Null only for a company with no people. PROTECT: they can't be deleted before handing over |
| `default_account_id` | FK → `accounts.id`, null, SET NULL | The LinkedIn page the app opens on for everyone in the company |
| `created_at`, `updated_at`, `created_by`, `updated_by` | | As on `users` |

### Audit columns

`created_at`, `updated_at`, `created_by` and `updated_by` come from one abstract model, `core/models/base.py: Audited`.
`users`, `companies` and `company_settings` all use it, so the definition is the same everywhere. Services fill
`created_by` / `updated_by` with the acting person's `users.id` (`common/audit.py: stamp()`). NULL means the
system: a migration or a command.

### The super admin and the keys

- Sign-up has two pages. Page 1 creates the person (after the email is confirmed); page 2 adds their company with
  `POST /api/v1/company`, which makes them its super admin. Page 2 can be skipped: "Add company" stays in the sidebar
  switcher and the profile menu until they add one. The person's own `created_by` and the company's `created_by`
  are their own `users.id`.
- Someone without a company can only reach their own sign-in details, `POST /api/v1/company`, invitations sent to
  their email (`GET /api/v1/auth/me` lists them; `POST /api/v1/auth/invitations/<id>/accept` joins as an admin) and
  the (empty) `GET /api/v1/accounts`. Those views are marked `@without_company()` (reads only:
  `@without_company(reads_only=True)`); every other endpoint answers 403 "Add your company first"
  (`apps/accounts/auth/authentication.py: IsSignedIn`). A new view is closed to them unless it is marked.
- Admins join through an invitation from the super admin (`auth_invitations.invited_by` = the super admin).
- **Transfer ownership** (`POST /api/v1/team/<id>/transfer-ownership`) changes `companies.super_admin_id` to the chosen
  admin in one transaction, under a row lock. The previous super admin becomes an admin in the same step.
- What a transfer changes and doesn't:

  | Row | `created_by`, `created_at` | `updated_by`, `updated_at` |
  |---|---|---|
  | `companies` | unchanged | the previous super admin, now |
  | both `users` rows | unchanged | the previous super admin, now |

  `created_*` never change after a row is created; `updated_*` record the last change, which is what they are for.
- The super admin can't remove themselves or be removed: they transfer ownership first.
- **Delete account** (Profile, `apps/accounts/services/account_deletion.py`): an admin's account is deleted and their work stays
  (`created_by` becomes NULL). When the super admin deletes their account, the company goes too, whoever else is in
  it: its accounts and everything under them, knowledge, settings, invitations and uploaded post images. The other
  members are taken out of the company and signed out. Confirmed with the password and, for the super admin, the
  company's name.
- **Delete company** (Settings → General, super admin): the same as above, but the super admin keeps their account,
  signed in without a company, and can add a new one or accept an invitation. Same confirmation.
- **Remove page** (Settings → General): one page and everything under it, its leads included. A company
  keeps at least one page, and every page has its LinkedIn link (each page once per company).
- Removing an admin takes them out of the company (`company_id` becomes null) and signs them out; their account and
  everything they created stay.
- A company created before sign-up existed (e.g. AVAIBE's imported data) gets its first super admin with
  `manage.py create_owner --company <slug> --email <email> --name <name>` (asks for the password). It refuses if the
  company already has one.
- `manage.py createsuperuser` is disabled, because every account belongs to a company. Platform staff sign up like
  anyone else, then `manage.py grant_staff <email>` opens the database screens for them.

## 4. Sign-in state

| Table | Columns | Notes |
|---|---|---|
| `auth_sessions` | `id` uuid PK, `user_id` FK CASCADE, `method` varchar(20) (`password` / `microsoft`), `user_agent` varchar(300), `created_at`, `last_used_at`, `expires_at`, `revoked_at` null, `revoked_reason` varchar(30) | One row per signed-in device. Index `auth_sess_user_active (user_id, revoked_at)` |
| `auth_refresh_tokens` | `id`, `session_id` FK CASCADE, `token_hash` varchar(64) unique, `created_at`, `expires_at`, `used_at` null | Only the SHA-256 hash is stored |
| `auth_invitations` | `id`, `email` varchar(320), `company_id` FK CASCADE, `token_hash` varchar(64) unique, `invited_by` FK null, `created_at`, `expires_at`, `accepted_at` null, `accepted_user_id` FK null, `revoked_at` null, `emailed_at` null | Single-use sign-up links for admins, valid 7 days. `emailed_at` = when the current link was emailed. Index `auth_inv_email` |
| `auth_password_resets` | `id`, `user_id` FK CASCADE, `token_hash` varchar(64) unique, `created_at`, `expires_at`, `used_at` null | Forgot-password links, single use, valid 60 minutes. Index `auth_reset_user_created (user_id, created_at)` |
| `auth_signup_requests` | `id`, `email`, `first_name`, `last_name`, `date_of_birth`, `gender`, `gender_custom`, `phone`, `password_hash` varchar(256), `token_hash` varchar(64) unique, `created_at`, `expires_at`, `confirmed_at` null, `user_id` FK SET_NULL null | Self-service sign-ups waiting for email confirmation. Nothing is written to `users` or `companies` until the link is opened, so an unconfirmed address never becomes an account or blocks the real owner of that email. Holds an Argon2id hash of the chosen password, never the password. On confirmation the personal details and the hash are wiped (the row only answers a second click with "already confirmed"); every row is deleted a day after its link expires, and with the account. Index `auth_signup_email_created (email, created_at)` |
| `auth_rate_events` | `id`, `kind` varchar(30) (`signin_failed_email` / `signin_failed` / `reset_requested` / `signup_requested`), `key_hash` varchar(64), `created_at` | Limits on attempts: wrong passwords per email (lockout), and failed sign-ins, reset requests and sign-ups per network. Only an HMAC-SHA256 of the email or IP address is stored, never the value; rows are deleted once their window passes. Index `auth_rate_kind_key_time` |
| `auth_flows` | `state` varchar(128) PK, `flow` json, `created_at` | A Microsoft sign-in in progress |

Values of `revoked_reason`: `signed_out`, `signed_out_remotely`, `password_changed`, `password_reset`, `token_reuse`,
`user_disabled`, `removed`.

## 5. Company data: `company_settings`

| Column | Type | Notes |
|---|---|---|
| `id` | bigint PK | |
| `company_id` | FK → `companies.id`, CASCADE | |
| `section` | varchar(30) | `segments` (audience definitions), `performance` (performance rules) or `brand` (brand kit) |
| `value` | json | Validated by the section's schema in `services/settings_store.py` |
| `created_at`, `updated_at`, `created_by`, `updated_by` | | Audit columns |

- Unique constraint `company_setting_unique_section (company_id, section)`.
- A section with no row uses the defaults. New companies start with an empty brand kit.
- Analytics read the settings of the company that owns the account being viewed. `check_account()` sets that
  company for the rest of the request, and middleware resets it between requests.

## 6. Passwords

- Passwords are hashed, not encrypted. Anything encrypted can be decrypted by whoever holds the key; a hash can't be
  turned back into the password by anyone, including us. Signing in hashes what was typed and compares the two.
- Algorithm: Argon2id with a random salt per password (Django's hasher). Older PBKDF2 hashes still work, and are
  re-hashed with Argon2id at the person's next sign-in.
- Rules: 8 to 128 characters with at least one letter and one number (`LetterAndNumberValidator`), and not similar
  to the name or email. There is no common-password list (removed at the product owner's request). The sign-up screen shows the first two as a checklist while typing, and
  asks for the password twice.
- Lockout: 5 wrong passwords for one email within 15 minutes lock that email for 15 minutes.
- Limit per network: 20 failed sign-ins from one IP address within 15 minutes, whichever accounts were tried, block
  that address for the rest of the window. This catches one source trying a common password on many accounts
  ("password spraying"), which the per-email lockout can't see. The limit is generous because a whole office or school
  can share one address.
- "No such email" and "wrong password" give the same message and take the same time, so the form can't be used to
  find out who has an account.
- Changing your password signs out your other devices.

## 7. Tokens

| | Access token | Refresh token |
|---|---|---|
| What | Signed JWT (HS256) with `sub` (user id), `sid` (session id), `typ`, `iat`, `exp`, `iss` | 48 random bytes |
| Lives | 15 minutes (`ACCESS_TOKEN_MINUTES`) | Until the session ends, at most 7 days (`REFRESH_TOKEN_DAYS`) |
| Stored on the server | No | Only its SHA-256 hash |
| Cookie | `avaibe_access`: httpOnly, SameSite=Lax, path `/` | `avaibe_refresh`: httpOnly, SameSite=Lax, path `/api/v1/auth/` only (was `/api/auth/` before 2026-12-11) |

- **Every request** checks the JWT, then loads the session, user and company in one query. Role, company and active
  status come from the database, not the token, so a change applies on the very next request.
- **Refresh:** when the access token expires, the app calls `POST /api/v1/auth/refresh` once and repeats the request.
- **Rotation:** each refresh token works once and is replaced. If a used token comes back more than 30 seconds later,
  someone copied it, and the whole session is revoked. Within 30 seconds it is treated as two tabs refreshing at the
  same time.
- **Ending sessions at once:** signing out, changing or resetting a password, deactivating or removing someone, and
  suspending their company all revoke sessions immediately.
- **CSRF:** cookies are sent automatically by browsers, so every write also needs the `X-CSRFToken` header. Sign-in is
  CSRF-protected too.
- **Signing key:** `JWT_SIGNING_KEY`, or one derived from `DJANGO_SECRET_KEY` when that isn't set. Changing it signs
  everyone out within 15 minutes.

## 8. How companies are kept apart

- `allowed_account_ids()` (`apps/accounts/auth/permissions.py`) returns only the accounts of the person's company. Every
  account-scoped endpoint goes through it, so posts, leads, analytics and AI runs are all limited to the company.
- Knowledge sources carry `company_id`. "Applies to every account" means every account of that company.
- Settings are per company (section 5).
- Team, invitation, company and settings endpoints only ever reach the person's own company. No one in the app
  works across companies.
- Super admin only: setting names (e.g. `ANTHROPIC_API_KEY`), the Claude key hint, and the company's AI usage and
  cost. Admins get a plain message (`apps/accounts/auth/permissions.py: for_viewer()`).

## 9. Links sent by email

Email is sent over SMTP when `EMAIL_HOST` and `DEFAULT_FROM_EMAIL` are set (`apps/accounts/services/emails.py`). Without
them, invitation links are shown to copy, and "Forgot password?" and "Create an account" are unavailable. In local
development only (`DEBUG` on and no mail server), the reset and confirmation links are returned in the API reply as
`dev_link` and shown on screen instead (`common.conf.dev_links`). Production always has `DEBUG` off.

**Self-service sign-up** ("Create an account" on the sign-in page, `apps/accounts/services/signups.py`)
- Page 1: first name, surname, date of birth, gender, mobile number, email and password. The password is checked
  against the rules (including not being like the name or email) and hashed at once.
- A confirmation link is emailed, valid 24 hours (`SIGNUP_VERIFY_HOURS`). Opening it confirms the email at once,
  creates the person (no company yet), signs them in and goes on to page 2 (the company). If the link was already
  used (for example an email security scanner opened it first), `register/confirm` answers 409 and the page asks them
  to sign in instead.
- The reply is the same whether or not the email already has an account. An existing person gets a "you already
  have an account" email with sign-in and reset links instead, and no second account is made.
- On page 2, a company name that's already registered is refused (409).
- At most 3 emails per address per hour (`SIGNUP_EMAILS_PER_HOUR`), 10 requests per IP address per hour
  (`SIGNUPS_PER_IP`). A newer link replaces an older one.
- `SIGNUP_ENABLED=false` turns it off, leaving invitations as the only way in.

**Invitations**
- Inviting someone, or regenerating their link, emails them the link.
- The link is also shown once to the person who invited, in case the email doesn't arrive.
- A failed send never cancels the invitation; the cause goes to the server log only.
- A new link replaces the old one, and `emailed_at` is reset.

**Password reset**
- The request gets the same reply whether or not the email has an account, and the email is sent in the background,
  so response time doesn't reveal it either.
- At most 3 links per person per hour (`PASSWORD_RESET_PER_HOUR`), and 10 requests per IP address per hour
  (`RESET_REQUESTS_PER_IP`). A newer link replaces an older one.
- No link for deactivated people or suspended companies.
- Setting the new password ends every session, clears the sign-in lock and signs this device in.

## 10. Endpoints

| Method and path | Who | Does |
|---|---|---|
| `GET /api/v1/auth/me` | anyone | Who is signed in, their company, sign-in options; sets the CSRF cookie |
| `POST /api/v1/auth/login` | anyone | Email and password → cookies |
| `POST /api/v1/auth/refresh` | refresh cookie | New access and refresh tokens |
| `POST /api/v1/auth/logout` | signed in | Ends this session |
| `POST /api/v1/auth/password` | signed in | Change (or first set) your password |
| `POST /api/v1/company/delete` | super admin | Delete the company and all its data, keeping your own account (password and the company's name). Its other members keep their accounts without a company and are signed out |
| `POST /api/v1/auth/account/delete` | signed in | Delete your own account (password; a super admin also types the company name). A super admin's company is deleted with all its data; its other members keep their accounts without a company |
| `GET /api/v1/auth/sessions` | signed in | Your signed-in devices |
| `DELETE /api/v1/auth/sessions/<id>`, `POST /api/v1/auth/sessions/sign-out-others` | signed in | Sign out one other device, or all others |
| `POST /api/v1/auth/password-reset/request` | anyone | Email a reset link |
| `GET /api/v1/auth/password-reset/check?token=`, `POST /api/v1/auth/password-reset` | valid link | Which account; set the new password |
| `GET /api/v1/auth/invitation?token=` | anyone | What an invitation link is for |
| `POST /api/v1/auth/signup` | valid link | Personal details and password → account, signed in |
| `POST /api/v1/auth/register` | anyone | Create an account: emails a confirmation link |
| `POST /api/v1/auth/register/confirm` | valid link | Confirm the email → the person is created and signed in (409 when already confirmed) |
| `POST /api/v1/auth/invitations/<id>/accept` | signed in, no company | Join the company that invited your email (as an admin) |
| `GET /api/v1/auth/microsoft`, `GET /api/auth/callback` | anyone | Microsoft sign-in (also accepts a pending invitation) |
| `GET /api/v1/company` | signed in | Your company's details, including `super_admin_id` (404 without a company) |
| `POST /api/v1/company` | signed in, no company | Add your company (name, LinkedIn company page, website, industry, country): you become its super admin. The LinkedIn page (required) becomes its first tracked page and the one the app opens on |
| `PUT /api/v1/company` | super admin | Change the company's name, website, country, industry, and the page the app opens on (`default_account_id`, a company page of this company) |
| `GET /api/v1/team` | signed in | `company_id`, `super_admin_id`, `admin_ids`, members (invitations: super admin only) |
| `POST /api/v1/team` | super admin | Invite an admin (`{"email": ...}`) |
| `DELETE /api/v1/team/<id>` | super admin | Take an admin out of the company (not yourself); their account stays |
| `POST /api/v1/team/<id>/transfer-ownership` | super admin | Make that admin the super admin; you become an admin |
| `DELETE /api/v1/team/invitations/<id>`, `POST /api/v1/team/invitations/<id>/renew` | super admin | Revoke an invitation, or regenerate its link |
| `PUT /api/v1/accounts/<id>`, `DELETE /api/v1/accounts/<id>` | super admin | Change a page's name and LinkedIn link; remove a page with its posts, numbers, leads, publishing queue and LinkedIn connection. The last page can't be removed |
| `POST /api/v1/accounts` | super admin | Add a LinkedIn company page: its name and LinkedIn link (required; a company page, not a personal profile; each page once per company) |
| `GET /api/v1/accounts/<id>/linkedin` | signed in | The page's LinkedIn connection and sync status (never the tokens) |
| `POST /api/v1/accounts/<id>/linkedin/connect`, `POST .../linkedin/page`, `DELETE /api/v1/accounts/<id>/linkedin` | super admin | Connect the page to LinkedIn (returns LinkedIn's sign-in address), choose which of the member's pages it is, disconnect |
| `POST /api/v1/accounts/<id>/linkedin/sync` | signed in | Sync the page's data now, at most once an hour per page (429 when too soon; a failed sync can be retried at once). `only_if_due`: only if the last attempt is over 6 hours old |
| `GET /api/v1/linkedin/usage` | signed in | The app's LinkedIn API calls today against its daily budget (counts only), calls per day, and the company's last sync |
| `GET /api/linkedin/callback` | anyone, with a valid state | LinkedIn sends the browser back here; the state ties it to the owner who started (single use, 10 minutes) |
| `GET /api/v1/settings` | signed in | The company's settings |
| `PUT /api/v1/settings/<section>`, `POST /api/v1/settings/<section>/reset` | super admin | Save or reset one section |

There is no endpoint to change a role: the only role change is a transfer of ownership.

## 11. Configuration (`.env`)

| Setting | Default | Purpose |
|---|---|---|
| `JWT_SIGNING_KEY` | derived from `DJANGO_SECRET_KEY` | Signs access tokens |
| `ACCESS_TOKEN_MINUTES` / `REFRESH_TOKEN_DAYS` | 15 / 7 | Token lifetimes |
| `INVITATION_DAYS` | 7 | Invitation link lifetime |
| `PASSWORD_RESET_MINUTES` / `PASSWORD_RESET_PER_HOUR` | 60 / 3 | Reset link lifetime and limit |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCK_MINUTES` | 5 / 15 | Sign-in lockout per email |
| `SIGNIN_FAILURES_PER_IP` / `RESET_REQUESTS_PER_IP` / `SIGNUPS_PER_IP` | 20 / 10 / 10 | Limits per IP address (per lockout window / per hour / per hour) |
| `SIGNUP_ENABLED` | `true` | Offer "Create an account" on the sign-in page |
| `SIGNUP_VERIFY_HOURS` / `SIGNUP_EMAILS_PER_HOUR` | 24 / 3 | Confirmation link lifetime and limit per address |
| `TRUSTED_PROXY_COUNT` | 0 (hosted: 4, set in `render.yaml`) | Proxies in front of the app. The visitor's address is read that many entries from the right of `X-Forwarded-For` (`apps/accounts/auth/client_ip.py`). Too low: every visitor looks like the proxy and shares one limit. Too high: visitors can fake their address |
| `BREVO_API_KEY`, `DEFAULT_FROM_EMAIL` | off | Invitation, sign-up confirmation and reset emails through Brevo's API over HTTPS (Render's free plan blocks SMTP). Takes priority over SMTP |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS` | off | The same emails over SMTP instead (hosts that allow it) |
| `EMAIL_BACKEND` | SMTP | Development only: the console backend prints emails to the log instead of sending |
| `FRONTEND_URL` | `http://localhost:5173` | Base address of the links in emails |

## 12. Migrations

| Migration | Does |
|---|---|
| `0022_companies_and_auth_tokens` | Creates `companies` and the sign-in state tables; adds audit columns and `company_id` to `users`, `accounts` and `knowledge_sources` |
| `0023_assign_existing_data_to_avaibe` | Puts existing accounts, knowledge and people into an "AVAIBE" company, then adds the user/company constraint |
| `0024_role_label_owner` | Label change only (`superadmin` shown as Owner); no data change |
| `0025_company_settings` | Creates `company_settings`, copies the old app-wide settings to AVAIBE (including the AVAIBE brand kit that used to be the default), drops `app_settings` |
| `0026_invitation_emailed_at` | Adds `auth_invitations.emailed_at` |
| `0027_password_resets` | Creates `auth_password_resets` |
| `0028_rate_events` | Creates `auth_rate_events` |
| `0029_signup_requests` | Creates `auth_signup_requests` |
| `0030_two_roles` | Adds `companies.super_admin_id` and `users.is_staff`. Former platform owners join AVAIBE (or the first company) and keep the database screens. Each company's super admin becomes its longest-standing owner, else admin, else member; viewers and editors become admins. Drops `users.role`, `users.can_switch_accounts`, `auth_invitations.role` / `can_switch_accounts`, and makes `company_id` required. No `created_*` value changes |
| `0031_personal_details_optional_company` | Adds the personal details to `users` and `auth_signup_requests` (splitting existing names into first name and surname), drops `auth_signup_requests.name` / `company_name` (and unconfirmed sign-ups from the old form), and makes `users.company_id` optional |
| `0032_assign_orphan_pages` | Pages and knowledge sources without a company join AVAIBE (or the first company) |
| `0033_remove_profile_publishing` | Drops `linkedin_connections` (stored member tokens) and `oauth_states`; planned posts lose `visibility`, `error`, `retry_at`, `attempts`; "publishing", "failed" and "missed" posts go back to draft |
| `0034_hashed_rate_limits` | Drops `auth_login_attempts` (plain emails); `auth_rate_events.ip_hash` becomes `key_hash` and also counts wrong passwords per email, hashed |
| `0035_audit_columns_link_people` | `ai_runs.created_by`, `knowledge_sources.created_by` / `updated_by`, `account_docs.updated_by` and `suggestion_decisions.decided_by` become foreign keys to `users` (SET NULL) instead of copied emails; existing emails are matched to people |
| `0036_name_stored_once` | Drops `users.name`; people with only that get it split into first name and surname |
| `0037_pages_belong_to_a_company` | `accounts.company_id` and `knowledge_sources.company_id` become required (NOT NULL) |
| `0038_drop_unused_page_documents` | Deletes the unused `member_totals` and `last_imports` page documents |

## 13. Not done yet

- A history of who changed what. The audit columns record only the creator and the last editor.
- Microsoft sign-in restricted to each company's own Microsoft tenant. Today one tenant is configured for the whole app.
