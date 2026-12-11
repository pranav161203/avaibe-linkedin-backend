# Documentation

Start here. This page says which document answers which question and explains the words used across the docs. The
rules and the full folder map are in [../AGENTS.md](../AGENTS.md).

## Which document do I need?

| I want to know... | Read |
|---|---|
| Where every folder is, the rules, where new code goes | [../AGENTS.md](../AGENTS.md) |
| How a request flows, the layers, step-by-step recipes | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Every endpoint | [API_CONTRACT.md](API_CONTRACT.md) |
| The tables and which app each will move to | [DATA_MODEL.md](DATA_MODEL.md) |
| Sign-in, tokens, roles, invitations, the team | [auth.md](auth.md) |
| How accounts, company data, tokens and personal data are protected | [SECURITY.md](SECURITY.md) |
| Hosting, settings, deploying, the first owner | [DEPLOYMENT.md](DEPLOYMENT.md) |
| What is done and what comes next (phases and gates) | [MILESTONES.md](MILESTONES.md) |
| Why something was decided | [DECISIONS.md](DECISIONS.md) |
| The original assignment | [product-brief.md](product-brief.md) |
| LinkedIn API versions and how to upgrade | [linkedin-api-versions.md](linkedin-api-versions.md) |
| Setting up Microsoft sign-in | [microsoft-signin-setup.md](microsoft-signin-setup.md) |
| Notes: AI-search question set, LinkedIn outreach | [aeo-question-set.md](aeo-question-set.md), [linkedin-outreach-notes.md](linkedin-outreach-notes.md) |

## The plan (docs/design/)

| Document | What it is |
|---|---|
| [design/system-architecture.md](design/system-architecture.md) | LinkedIn Intelligence: system architecture and data design (jobs, budget, tables, API, phases) |
| [design/learning-plan.md](design/learning-plan.md) | Cracking the LinkedIn algorithm: the continuous learning plan (black-box method, experiments) |
| [design/feed-model.md](design/feed-model.md) | How the LinkedIn algorithm works: our working model (hypotheses to test) |

## Suggested reading order

1. [../AGENTS.md](../AGENTS.md): the map and the rules.
2. [../README.md](../README.md): get it running.
3. [ARCHITECTURE.md](ARCHITECTURE.md): how the parts fit.
4. [API_CONTRACT.md](API_CONTRACT.md) and [DATA_MODEL.md](DATA_MODEL.md): look things up when you need them.
5. [design/](design/): before building anything from the plan.

## Words used in these docs

| Word | Meaning |
|---|---|
| Company | One customer organisation. Its people only ever see its own data (tenant) |
| Owner / super admin | The one person who runs a company's setup. "Owner" on screen, `superadmin` in code |
| Page / account | A LinkedIn company page the company tracks (model `Account`, URLs `/accounts/...`) |
| Connection | A page connected to LinkedIn's API with a page admin's tokens (`PageConnection`) |
| Sync | Pulling a connected page's posts, numbers and audience from LinkedIn into our tables |
| Snapshot | A post's numbers at a checkpoint after publishing (today 1 h, 6 h, 24 h, 48 h, 7 d; the plan adds more) |
| P-ID | The app's own post ID, e.g. P-0042, kept from plan to published post |
| Post now | Posting a planned post on the company page through LinkedIn's API, when a person presses the button |
| Mark as posted | Telling the app a post was published on LinkedIn by hand (carousels, videos) |
| Market profile | A company's countries, industries, time zone, currency and posting hours (Settings → Market) |
| Relevant reach | The part of a post's reach in the company's target segments |
| Suggestion | Advice with evidence and confidence; the team decides Implemented / Later / Not implemented |
| Algorithm card | (Plan) each page's measured effects with confidence intervals, refit monthly |
| Gate | (Plan) the check that must pass before the next phase starts |
