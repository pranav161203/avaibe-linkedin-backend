"""Fixed values the app is built on (formats, statuses, sources, roles, limits), one module per topic. Models,
schemas and services import them from here instead of typing the lists out themselves, so each list exists once.

    posts.py        post formats, goals, snapshot checkpoints, metrics, audience dimensions, page-daily fields
    publishing.py   planned-post statuses and formats, carousel themes, poll durations
    leads.py        lead sources and pipeline stages
    accounts.py     LinkedIn page kinds (and which are shown), competitor segments
    people.py       roles, genders, sign-up age, name and password limits
    ai.py           Claude feature options and limits
    suggestions.py  suggestion decisions and verdicts, measuring window, evidence minimums

Bottom layer: this package imports nothing from the app (tested in tests/test_architecture.py).
"""
