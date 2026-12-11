# Keeping up with LinkedIn's API

LinkedIn releases a new version of its Marketing APIs (which include the Community Management API the app uses) every
month, named `YYYYMM`. Each version is supported for at least a year, then refused with HTTP 426
(`NONEXISTENT_VERSION`). The app sends one version on every call: `LINKEDIN_API_VERSION` in `common/conf.py`.

| Version in use | Released | Checked | Supported until (at least) |
| --- | --- | --- | --- |
| 202611 | November 2026 | 2026-12-08 | November 2027 |

## How the app keeps up

- **Data:** the app syncs a connected page every 6 hours when someone opens it, plus one full sync a day
  (`apps/linkedin_connect/services/connection.py`). Nothing to do by hand.
- **Version age:** `tests/test_linkedin_version.py` fails once the version is `VERSION_UPDATE_MONTHS` (10) months
  old, two months before LinkedIn may retire it. CI then blocks pushes until the version is moved on.
- **A retired version:** if LinkedIn refuses the version anyway (for example `LINKEDIN_API_VERSION` set to an old value
  on Render), sync, Connect and Post now show "LinkedIn no longer accepts the API version this app uses" and the
  server logs an error naming this file.
- **Monthly check:** once a month, read LinkedIn's
  [recent changes](https://learn.microsoft.com/en-us/linkedin/marketing/integrations/recent-changes) for anything that
  touches what the app uses: posts, images, `organizationalEntityFollowerStatistics`, `organizationPageStatistics`,
  `organizationalEntityShareStatistics`, `videoAnalytics`, `networkSizes`, `organizationAcls`, and the lookups of
  industries, functions, seniorities and places. Write the date in the table above. A new metric or format worth adding
  goes on the roadmap.

## Moving to a newer version

1. Read the recent-changes entries between the current version and the new one, and the
   [migrations page](https://learn.microsoft.com/en-us/linkedin/marketing/integrations/migrations), for the endpoints
   listed above.
2. Change the default in `common/conf.py` and the example in `.env.example`. If `LINKEDIN_API_VERSION` is set on Render,
   change or remove it there too.
3. Adjust `apps/ingestion/services/sync.py`, `linkedin_publish.py` and the mock (`dev_tools/mock_linkedin`) for any
   field that changed, then run the tests.
4. After the push, run a sync from Settings and check that it finishes without an error.
5. Update the table above.
