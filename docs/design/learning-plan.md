# Cracking the LinkedIn algorithm: our continuous learning plan

Plan, 2026-12-10 (arjun). We cannot see LinkedIn's code, but we can learn how its feed treats each page. The platform
treats the feed as a black box: it records what goes into every post, measures what comes out, learns the patterns,
proves them with experiments and relearns every month.

Related: [feed-model.md](feed-model.md) (how we think the feed works) and
[system-architecture.md](system-architecture.md) (the system that runs this plan).

## What cracking it means

We have cracked the algorithm for a page when the platform can explain, predict and improve that page's reach with
numbers it can defend. Targets are proposals for the team to agree.

| Measure | What it shows | Proposed target | Checked |
|---|---|---|---|
| Explained factors | Factors on the algorithm card with medium or high confidence | 6 or more after 90 days of posting | Monthly |
| Forecast error | Median error of the 7-day forecast made from the 4-hour snapshot | Under 30% | Monthly |
| Suggestion win rate | Share of implemented suggestions judged "worked" | Above 50%, and rising | Monthly |
| Relevant reach | Median 7-day relevant reach per post, against the first month | Up each quarter | Quarterly |
| Change detection | Time from a LinkedIn change to our flag | Within one monthly cycle | When it happens |

## The black-box method

What goes in (content, writing, timing, page state, early reaction) → **LinkedIn feed** (a black box: we never see its
code or weights) → what comes out (reach, audience and engagement at 11 points). Our learning engine connects them:
patterns from history, proof from experiments, forecasts and each page's algorithm card. Its output is the next post:
a proven suggestion or a planned test. The loop never stops.

## What goes in

The same features are saved for every post, so any two posts can be compared.

| Group | Features | Source |
|---|---|---|
| Content | Format, length, number of lines, media count, has link, link position, hashtags, mentions | Post record |
| Topic | Pillar, topic, target audience | Claude tags, spot-checked by the team |
| Writing | Hook type of the first line (question, number, bold claim, story), call to action (real question, bait, none), tone, originality, clarity | Claude tags |
| Timing | Local day and hour, time slot, holiday, days since the last post, posts that week | Calculated |
| Page state | Followers at posting, follower growth over 30 days, the page's recent median reach | Calculated |
| Early reaction | Impressions, reactions and comments at 1 h, 2 h, 4 h; time to the page's first reply | Snapshots |
| Experiment | Arm, if the post is in a test | Assignment table |

Early-reaction features are used only for forecasts, never to explain what to write: they are results, not choices.

## What comes out

Measured at 11 checkpoints from 1 hour to 30 days. One primary outcome drives decisions: **7-day relevant reach**. Two
guardrails, engagement rate and leads, make sure no change raises reach while hurting quality or business.

| Group | Measures | Why it matters |
|---|---|---|
| Reach | Impressions and unique impressions at each checkpoint; follower multiple | How far LinkedIn spread the post |
| Right audience | Relevant reach; audience share by country, seniority and industry | Whether it reached the people who matter |
| Response | Engagement, comment, repost and click rates; reaction mix; conversation quality | How people responded |
| Distribution shape | Early speed, breakout ratio, curve type, half-life | How LinkedIn handled it over time |
| Business | Page visits, new followers, website clicks, leads linked to the post | Whether it led to business |

## The learning ladder

Each level needs more posts than the one below; a new page starts at the bottom. Thresholds are working estimates.

| Level | Question | Method | Needs |
|---|---|---|---|
| 1 Describe | What happened? | Baselines, labels and curve types | The first 10 posts |
| 2 Explain | Which factors go with more reach? | Regression and the algorithm card | About 30 posts |
| 3 Prove | What causes more reach? | Coin-flip experiments, one variable at a time | About 10 posts per arm |
| 4 Predict | Where is this post heading? | Forecast from the 1 h to 4 h snapshots | About 60 posts with complete snapshots |
| 5 Prescribe | What should we post next? | Ranked suggestions, 80/20 explore and exploit | 2 to 3 months of tracked outcomes |
| 6 Generalise | What holds across pages? | Mixed-effects model over all pages | 10+ active pages, with consent |

- Levels 1 and 2 use pandas and statsmodels from the first month.
- Level 4 starts as a log-linear regression on early snapshots; gradient boosting or quantile regression at about 150 posts.
- Level 5 starts with the 80/20 rule; later a multi-armed bandit (Thompson sampling) can choose formats, topics and slots.
- Level 3 is where patterns become proof.

## Experiments

A coin flip decides one detail of each post, so the only systematic difference between the two groups is that detail.
Low-risk toggles run on every post; bigger bets use the 20% exploration share.

1. Write the hypothesis and the primary metric before starting.
2. At draft time, a coin flip assigns each new post to arm A or B; the editor shows the arm.
3. Two toggles can run at once if assigned independently; regression separates their effects.
4. Stop at the planned size (default 10 posts per arm), not when the result looks good.
5. Analyse with medians, a Mann–Whitney test, log regression with other factors held fixed, and a confidence interval.
6. Verdict: supported, not supported or inconclusive. An inconclusive test can be extended once.
7. A supported result becomes "tested" on the algorithm card and is re-tested after 6 months.

The first six tests, in order (a 20-post toggle test takes about 5 weeks at 4 posts a week):

| Order | Experiment | Arm A | Arm B | Type | Primary metric |
|---|---|---|---|---|---|
| 1 | Link placement | Link in the post | Link in the first comment | Toggle | 7-day relevant reach; website clicks as guardrail |
| 2 | Closing question | Specific question at the end | No question | Toggle | Comment rate and conversation quality |
| 3 | Hook style | Question opening | Bold statement or number | Toggle | Click rate and 7-day impressions |
| 4 | Length | Short (under ~600 characters) | Long (over ~1,300 characters) | Toggle | 7-day relevant reach |
| 5 | Format | Document carousel | Single image | Exploration | 7-day relevant reach |
| 6 | Time slot | Morning slot | Midday slot | Toggle | 24-hour impressions |

## The continuous learning cycle

| When | What runs | What it produces |
|---|---|---|
| Every 10 minutes | Snapshots of new posts | Growth curves |
| Daily | Syncs, baselines, labels, curve types, outcome checks | Updated scores and "data as of" times |
| Weekly | Suggestions, experiment progress, the 80/20 plan | Next week's post plan |
| Monthly | Algorithm card refit, forecast accuracy, change check, Claude tag audit | A new card version; change flags |
| Quarterly | Model review, stale rules retired, old findings re-tested, targets reviewed | Updated methods and targets |

How we spot a LinkedIn change:

- **Card comparison**: an effect that moves outside its old confidence interval is flagged.
- **Forecast errors**: misses in the same direction for several weeks raise a CUSUM flag.
- **Baseline shifts**: a sudden step in median reach across many pages at once points to LinkedIn.
- **Response**: flags appear on the Insights page; affected suggestions drop to low confidence until re-tested.

## Claude's role, and how we check it

Claude reads and writes text; the statistics decide what works.

| Task | What Claude does | How we check it |
|---|---|---|
| Tag posts | Pillar, topic, hook type, call to action, tone, originality | Each month, re-tag a sample and measure agreement with earlier tags and team spot checks |
| Label comments | Discussion, question, generic, praise, negative, spam | Team spot check of 20 comments a month |
| Review drafts | Clarity, value, originality, audience fit, with fixes | Check that the review score goes with 7-day relevant reach; if not, re-weight or rewrite the prompt |
| Word suggestions | Turns statistical findings into plain advice | Numbers come only from the database; Claude may not add any |
| Strategy ideas | New topics from the knowledge base and trends | Treated as exploration and judged by results |

Every tag stores its prompt version. Claude calls are cached by text hash, their cost is logged and capped per
company, and prompts never contain personal data.

## Learning across pages

Useful at about 10 active pages; until then each page learns only from its own history.

- **Model**: mixed-effects (statsmodels `MixedLM`): shared effects plus each page's own difference.
- **New pages** start from the shared effects and move toward their own as posts build up.
- **Segments**: compare industries or regions only when each has enough pages.
- **Privacy**: only aggregated, anonymised numbers; no post text or names shared between companies.
- **Permission**: each company opts in through Settings; check LinkedIn's API terms first.

## Guardrails

What we never do: engagement pods, bots, automated comments or likes, fake accounts; scraping LinkedIn or using private
endpoints; automatic posting (a person always presses publish).

How we avoid fooling ourselves:

- **Minimum sample sizes**: 8 posts per group for patterns, 10 per arm for tests.
- **Many factors, few posts**: adjust for multiple comparisons (Benjamini–Hochberg); mark surprising single results
  "needs replication".
- **Holdout check**: forecast models are scored on posts they were not trained on.
- **Patterns vs proof**: history results are "pattern"; only experiments earn "tested".
- **Honest display**: every number shows its confidence and sample size; missing data is shown as missing.
- **Re-testing**: tested findings expire after 6 months and return to the backlog.
