# Milestones

The backend is built one phase at a time. The product owner decides what comes next. When a phase or a task in it is
finished, update its row here and log any new decision in [DECISIONS.md](DECISIONS.md).

Status words: **Done**, **Partly done**, **Not started**. Phases 1 to 4 come from
[design/system-architecture.md](design/system-architecture.md); each one is useful on its own and must pass its
gate before the next starts. No dates are set yet: they depend on LinkedIn API access and team size.

## Status

| # | Phase | Status | What it delivers |
|---|---|---|---|
| — | The app today | Done | Sign-in and teams, company pages, LinkedIn connect and sync (in a background thread), imports, analytics, suggestions with decision tracking, Claude features, planner with approval and Post now, calendar, leads, knowledge base, News page (RSS feeds and news APIs, per-source rules) |
| 0 | Restructure | Done (2026-12-11) | Domain apps under `apps/`, `common/`, `services/`; API under `/api/v1/`; DRF serializers for input; pinned dependencies; stricter production settings; docs rewritten (AGENTS.md, docs/) |
| 0b | Models into their apps | Not started | Move each model from `core/models` into the app that owns it ([DATA_MODEL.md](DATA_MODEL.md) last column) with state-only migrations (`SeparateDatabaseAndState`, same `db_table`). `sqlmigrate` must print no SQL. The custom user model goes last. Rehearse on a copy of the Neon data before pushing |
| 1 | Foundation | Not started | See below |
| 2 | Visibility | Not started | See below |
| 3 | Learning | Not started | See below |
| 4 | Prediction and scale | Not started | See below |

## Phase 1: Foundation

Complete, reliable history comes first, because every later phase depends on it.

- `linkedin_client` becomes the single gateway: versioned headers, paging, budget check, call log, error types, raw
  response save.
- Budget manager: `api_quota` table, atomic check-and-take per call, priorities P0–P3 with a 30% reserve, daily reset
  at 00:00 UTC, Settings → API usage.
- Job queue and worker (new `jobs` app): PostgreSQL-backed queue (Procrastinate or django-q2), a worker process on
  Render, `job_run` rows, dedupe keys, timeouts, dead-letter list, advisory lock per company and stream.
- Raw and clean tables: `raw_api_response` (60 days), `post`/`post_version`, `post_snapshot` with 11 checkpoints
  (1 h to 30 d), `post_metric_daily`, `page_metric_daily`, `audience_snapshot`, `video_metric`, `reaction_mix`.
- Lookup cache (`ref_geo`, `ref_taxonomy`, `ref_organization`), token refresh, the seven failure types, circuit
  breaker, `sync_state` for "data as of" times, nightly backups.
- New `notifications` app when reminders and alerts move to jobs.

**Gate:** 7 days of syncs with no lost snapshots and no quota breach.

## Phase 2: Visibility

Derived metrics, page baselines and labels, curve types, the Post detail and Audience pages, pre-publish rule checks
and Claude review in the editor.

**Gate:** every new post gets a curve type and a label automatically.

## Phase 3: Learning

Experiments with coin-flip assignment, algorithm card v1, suggestion outcomes, monthly re-check, the Insights and
Experiments pages.

**Gate:** the first experiment finished and about 40 posts in history.

## Phase 4: Prediction and scale

Predicted ranges, the 80/20 planner, embeddings (pgvector), the Conversations page, cross-page learning with consent,
LinkedIn's higher API tier once past about 30 pages.

## Open questions before Phase 1

From [design/system-architecture.md](design/system-architecture.md): which API products and scopes the app has; the
daily limits of endpoints not called yet; the maximum post URNs per share-statistics call; whether per-post viewer
demographics exist in the API; daily statistics (unique impressions, how far back, incomplete days); how activity IDs
map to post URNs; whether video and document upload APIs are open; refresh-token availability and lifetimes;
LinkedIn's storage terms; Render worker and Neon compute hours; where today's per-post audience data comes from.
