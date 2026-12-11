# How the LinkedIn algorithm works: our working model

Working model, 2026-12-10 (arjun). LinkedIn decides who sees a post in stages: a quality check, a small test audience,
ranking by each member's predicted interest, and wider spread when people respond. Nobody outside LinkedIn knows the
exact model or its weights. This model is built from LinkedIn's public statements, written from memory without web
access, and treated as **hypotheses our own data must confirm**.

Related: [learning-plan.md](learning-plan.md) (how we test this model) and
[system-architecture.md](system-architecture.md) (the system that runs it).

## The feed pipeline

Each stage narrows the field, and every member action feeds back in (a simplified version of what LinkedIn engineers
have described):

1. **Post published**: text, media and author go into the feed system.
2. **Quality and integrity check**: spam, bait and low-quality content is held back.
3. **Understanding**: embeddings capture the topic, language and entities.
4. **Candidate retrieval**: per member, posts from follows, network and matching interests.
5. **Ranking**: predicts dwell, reactions, comments, reposts and skips.
6. **Re-ranking and policies**: mixes topics and formats, limits repeats from one author.
7. **Member's feed**: what the member sees, in order.

**Continuous learning**: every view, reaction and skip updates the models and decides whether the post goes wider.
That loop is why a post's reach keeps changing after it is published.

## The life of one post

| Phase | Time since posting | What happens | Our snapshots |
|---|---|---|---|
| Quality check | Minutes | Spam and bait held back | none yet |
| Small test | First hours | Shown to some followers first | 1 h, 2 h |
| Early reaction | 1 to 6 hours | Response beats or misses expectation | 4 h, 6 h |
| Spread or stall | 6 hours to 3 days | Good response: shown more widely | 12 h to 72 h |
| Long tail | 3 to 30 days | Spread slows; final numbers | 7 d, 14 d, 30 d |

Phase lengths are our estimates, not LinkedIn figures; the app's growth curves will show the real timing per page.

## Signals that matter

LinkedIn has never published the weights. **Stated** = LinkedIn has said it publicly in general terms. **Reported** =
widely reported by marketers, not confirmed. **Ours to test** = a hypothesis.

| Signal | What it means | Confidence | How we measure it |
|---|---|---|---|
| Relevance to the member | How well the topic matches the member's job, industry, skills and activity | Stated | Relevant reach: share of the audience in target segments |
| Dwell time | How long people stay on the post, even without reacting | Stated | Not available for text and image posts; video watch time through the API |
| Comments and conversation | Thoughtful comments and replies, valued more than quick reactions | Stated; weights unknown | Comment rate, conversation quality, page reply time |
| Reactions | Likes and the other reaction types | Stated; weights unknown | Reaction rate and mix |
| Reposts | People sharing the post to their network | Stated; weights unknown | Repost rate |
| Clicks | "See more", link and profile clicks | Reported | Click rate |
| Relationship | Whether the member has interacted with the page before | Stated in general terms | Not visible per member; follower vs non-follower reach, if the API gives it |
| Freshness | Newer posts preferred; most stop spreading within days | Reported | Half-life and curve type |
| Quality and authenticity | Spam, engagement bait, misleading or repetitive content held back | Stated | Pre-publish rule checks; bait flags against reach |
| Expertise and original insight | Posts that share real knowledge or advice are favoured | Stated in general terms (around 2023) | Claude's originality and value scores against reach |
| Format | Whether text, image, carousel, video or poll is pushed differently | Ours to test | Format effects on the algorithm card |
| External links | Whether a link in the post reduces reach | Ours to test | Link vs no-link experiment |

## Semantic matching

LinkedIn turns each post and each member into embeddings (lists of numbers that capture meaning). Posts whose meaning
sits close to a member's interests become candidates, even if the member does not follow the page.

1. **Post embedding**: what the post is about, not just its words.
2. **Member embedding**: from the profile (title, industry, seniority, location, skills) and behaviour.
3. **Match**: members close to the post become candidates (a "two-tower" model).
4. **Then ranking**: a match only puts the post on the shortlist; predicted engagement and quality decide.

What follows for a page: make the topic obvious; write for one audience (name the problem, industry and role); keep
consistent pillars (ours to test); hashtags matter less (reported); reach beyond followers is possible.

## Why some posts spread and others stall

A post spreads when its early audience responds better than LinkedIn expected, and stalls when they ignore it.
"Expected" depends on the member, the page's history and the format. What shapes the early response: who sees it
first (post when followers are active), the first lines before "see more", a clear topic, conversation (a specific
question and the page replying), and outside events and luck (one post proves nothing).

| Curve type | What it looks like | What it likely means |
|---|---|---|
| Stalled | A small start, then almost flat after 4–6 h | Failed the small test |
| Steady | Slow, even growth, mostly from followers | Passed the quality check but did not break out |
| Breakout | Fast early growth, then a second jump between 6 h and 24 h | Passed the test and was shown more widely |
| Late bloomer | Quiet first day, then growth after a repost or a wave of comments | A later trigger restarted distribution |

These shapes are our interpretation; the app checks them against real curves before relying on them.

## Myths and claims: evidence status

| Claim | Evidence status | What we will do |
|---|---|---|
| The first 60 minutes decide everything | No confirmed universal threshold | Test whether 1 h and 2 h numbers predict 7-day results, page by page |
| Dwell time affects ranking | Stated by LinkedIn | Use video watch time; for other posts, clicks and comments |
| Comments always outweigh likes | Weights not disclosed | Compare posts with many early comments vs many early reactions |
| External links always reduce reach | Not established | Experiment: link in the post vs no link |
| A link in the first comment avoids the penalty | Not established | Experiment, after the link test |
| Carousels always perform better | Depends on audience and content | Format effect on the algorithm card |
| Posting every day guarantees growth | Not proven | Consistency score against follower growth |
| Editing a post destroys reach | Unverified | Compare edited and unedited posts (edit history is stored) |
| Three hashtags are optimal | Not an official rule | Hashtag count as a model factor |
| "Comment YES" bait boosts reach | LinkedIn has said it reduces engagement bait | Flag it in pre-publish checks; never recommend it |
| Engagement pods and bots help | Against LinkedIn's rules; risks reduced reach and lost API access | Never used |
| AI-written posts are banned | False; generic, low-value content is the concern | Claude helps write; the review checks originality |
| Non-followers can see our posts | Yes, through interest matching | Track follower multiple and relevant reach |
| There is one best posting time | Not established; depends on the audience | Best-time heatmap for each page |

## What this means for our app

| Stage | Can we measure it? | How the app influences it |
|---|---|---|
| Quality check | Indirectly: stalled curves, bait flags | Rule checks and Claude review before posting |
| Small test | Yes: 1 h, 2 h and 4 h snapshots | Posting at the page's best times |
| Early reaction | Yes: early speed, early comments | Strong first lines, a clear topic, fast replies |
| Relevance | Yes: audience demographics, relevant reach | Audience fit check, pillars, target segments in Settings |
| Conversation | Yes: comment rate, conversation quality, reply time | Specific questions; Conversations page with drafted replies |
| Wider spread | Yes: breakout ratio, curve type, follower multiple | Learns which posts break out and suggests more like them |
| LinkedIn changes | Yes: monthly re-check of the algorithm card | Flags changed effects and updates suggestions |

## Limits of this model, and sources to check

- **We cannot know**: exact signal weights, decisions per member, the size of the test audience, internal quality scores.
- **We can know**: how each page's posts behave over time, which factors move reach for that page, and when that changes.
- Every claim is labelled Stated, Reported or Ours to test; only experiments on our own pages make a claim "tested".

This was written from memory and cites no pages yet. Before sharing it outside the team, find and link the originals:

- [ ] LinkedIn Engineering blog posts on feed ranking (candidate retrieval, first- and second-pass ranking, re-ranking) and dwell time.
- [ ] LinkedIn's statements on engagement bait and on favouring knowledge and advice content.
- [ ] LinkedIn's Professional Community Policies on inauthentic behaviour and automation.
- [ ] The 2026 announcements cited in our internal notes (LLM-based ranking, reducing generic AI content). Read the originals before quoting any date or figure.
