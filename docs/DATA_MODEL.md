# Data model

The tables as they are today. All models live in `core/models/<area>.py` and are re-exported from
`core/models/__init__.py` (`from core.models import Post`). Every model sets an explicit `db_table`, so **phase 0b**
can move each model into the app that owns it (see the last column) with state-only migrations and no table rename.

Times are stored in UTC. "Company" scoping: a page (`Account`) belongs to a `Company`; everything under a page is
reached through it, so filtering by the person's pages (`allowed_account_ids`) scopes the data.

The planned tables of the LinkedIn Intelligence plan (raw / clean / features / results layers, `api_quota`,
`job_run`, `post_snapshot` with 11 checkpoints...) are in [design/system-architecture.md](design/system-architecture.md).

## People and companies (`users.py`, `companies.py`, `base.py`) → `accounts`, `workspace`

| Model | Table | One row per | Key columns and rules |
|---|---|---|---|
| `User` | `users` | Person who can sign in | email (unique), first_name, last_name, date_of_birth, gender, phone, company (at most one), is_active, is_staff (for /admin). The custom user model (`AUTH_USER_MODEL = core.User`) |
| `Company` | `companies` | Customer organisation | name, slug, website, country, industry, is_active, super_admin (the Owner), default_account (the page the app opens on) |
| `CompanySetting` | `company_settings` | Company × Settings section | section, value (JSON). Unique (company, section) |
| `Audited` | (abstract) | — | created_at, updated_at, created_by, updated_by (links to `users.id`, never copied emails) |

## Sign-in (`auth_tokens.py`) → `accounts`

| Model | Table | One row per | Key columns and rules |
|---|---|---|---|
| `AuthSession` | `auth_sessions` | Sign-in on one device | user, method, user_agent, last_used_at, expires_at, revoked_at. The access token carries its id |
| `RefreshToken` | `auth_refresh_tokens` | Refresh token | session, token_hash (only the hash), expires_at, used_at. Rotated on each use; reuse ends the session |
| `Invitation` | `auth_invitations` | Invitation to join as admin | email, company, token_hash, invited_by, expires_at, accepted_at, revoked_at |
| `PasswordReset` | `auth_password_resets` | "Forgot password" link | user, token_hash, expires_at, used_at. Single use |
| `SignupRequest` | `auth_signup_requests` | Unconfirmed sign-up | personal details + password hash until the email is confirmed; nothing personal kept after |
| `RateEvent` | `auth_rate_events` | Counted attempt (limits) | kind, key_hash (email or IP as a keyed hash) |
| `AuthFlow` | `auth_flows` | Microsoft sign-in or LinkedIn connect in progress | state (key), flow (JSON: nonce, PKCE...) |

## Pages (`accounts.py`) → `pages`

| Model | Table | One row per | Key columns and rules |
|---|---|---|---|
| `Account` | `accounts` | LinkedIn page a company tracks | name, kind (company pages only are shown: `SHOWN_KINDS`), linkedin_url, linkedin_urn, company (NOT NULL), is_test |
| `PageDaily` | `page_daily` | Page × day | impressions, unique_impressions, clicks, reactions, comments, reposts, page_views, unique_visitors, new_followers. Unique (account, date) |
| `PageAudience` | `page_audience` | Page × date × audience × dimension × value | audience (followers / visitors), total, count, pct. Unique |
| `AccountDoc` | `account_docs` | Page × document kind | data (JSON: page checklist, competitors), updated_by. Unique (account, kind) |

## Posts (`posts.py`) → `content`

| Model | Table | One row per | Key columns and rules |
|---|---|---|---|
| `Post` | `posts` | Post | account, ref (P-0042), post_url, linkedin_post_id, published_at, format, goal, topic, industry, keywords, hashtags, caption, deleted_on_linkedin_at (set by a sync when the post is gone from LinkedIn: hidden in the app, numbers kept; cleared if it comes back) |
| `Snapshot` | `snapshots` | Post × checkpoint (1h, 6h, 24h, 48h, 7d) | impressions, members_reached, clicks, reactions, comments, reposts, video_views, poll votes, followers_gained... Nullable: "not recorded" is not zero. Unique (post, checkpoint) |
| `PostAudience` | `post_audience` | Post × dimension × value | pct. Unique |
| `Counter` | `core_counter` | Named counter | value (used for P-IDs) |

## Publishing (`publishing.py`) → `content` / `publishing`

| Model | Table | One row per | Key columns and rules |
|---|---|---|---|
| `PlannedPost` | `planned_posts` | Planned post | account, ref, format, caption, images (JSON list of {file, alt}, 1 to 20; 2 or more = multi-image post), media_file, details (JSON: carousel, poll), target_geos, target_industries, target_seniorities (JSON lists of {code, name}: the follower countries, industries and seniority levels a targeted post is shown to; all [] = everyone), scheduled_at, status (draft → approved → published), goal, topic, approved_at, auto_publish (post by itself at scheduled_at), publish_attempted_at (the single scheduled attempt), publish_error (why a scheduled post didn't go out), published_at, linkedin_urn, post (the tracked post once published) |

## LinkedIn connection (`linkedin.py`) → `linkedin_connect`

| Model | Table | One row per | Key columns and rules |
|---|---|---|---|
| `PageConnection` | `linkedin_page_connections` | Connected page | access_token_enc, refresh_token_enc (Fernet, `common/crypto.py`), expires_at, scopes, sync_status, last_synced_at, last_full_sync_at, sync_error |
| `SyncRun` | `linkedin_sync_runs` | Round of LinkedIn calls | kind (full, quick, connect), trigger, status, calls, by_endpoint (JSON), throttled, failed_calls. Used for the daily budget |
| `LinkedInName` | `linkedin_names` | LinkedIn code | kind (geo, industry, function, seniority), code, name. Unique (kind, code). Looked up once, kept |

## Leads (`leads.py`) → `leads`

| Model | Table | One row per | Key columns and rules |
|---|---|---|---|
| `Lead` | `leads` | Enquiry | account, received_on, source, post (attribution), company, industry, in_target_market, role, decision_maker, service, stage, value, closed_on, UTM fields, replied_at, qualified. Business facts only, no personal details |

## News (`news.py`) → `news`

| Model | Table | One row per | Key columns and rules |
|---|---|---|---|
| `NewsArticle` | `news_articles` | Article from a stored news API, per list | feed_key (hash of topic, scope, countries), provider, topic, scope, countries, url, title, source, published_at, summary, image, fetched_at. Unique (feed_key, provider, url). Public news shared by every company, no company or personal data. Deleted after 30 days |
| `NewsFetch` | `news_fetches` | Request to a news API | provider, feed_key, fetched_at, ok, articles, note. What the per-day, per-30-days and per-window budgets count. Deleted after 31 days |

## Suggestions (`suggestions.py`) → `recommendations`

| Model | Table | One row per | Key columns and rules |
|---|---|---|---|
| `SuggestionDecision` | `suggestion_decisions` | Page × suggestion key | status (implemented, later, not implemented), until, decided_by. Unique (account, key) |
| `SuggestionRecord` | `suggestion_records` | Implemented / not implemented suggestion | key, title, area, status, before (JSON numbers), how (what the app saw; empty = marked by hand), verdict, note, verdict_by |
| `SuggestionSeen` | `suggestions_seen` | Data-driven suggestion while shown | key (lead ids dropped), title, area, first_seen, last_seen. Unique (account, key) |

## AI and knowledge (`ai.py`, `knowledge.py`) → `ai`, `content`

| Model | Table | One row per | Key columns and rules |
|---|---|---|---|
| `AIRun` | `ai_runs` | Claude request | account, kind, focus, status, model, input_tokens, output_tokens, cost_usd, result (JSON), error. Counts toward the daily limit |
| `KnowledgeSource` | `knowledge_sources` | Pasted text or uploaded file | title, kind, file_name, content, chars, company (NOT NULL) |
| `KnowledgeChunk` | `knowledge_chunks` | Passage of a source | source, index, heading, text. Unique (source, index) |
