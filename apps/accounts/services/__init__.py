"""Sign-in and identity: passwords, tokens, invitations, companies. See docs/auth.md for the design.

- passwords.py    rules for a new password (Django's validators), setting and checking it
- tokens.py       sessions, access tokens (signed JWT) and refresh tokens (rotated, stored as hashes)
- signin.py       email + password sign-in with a lock after repeated failures
- sessions.py     a person's signed-in devices: list, sign one or all others out
- account_deletion.py  deleting your own account (and, for a super admin, the whole company)
- invitations.py  sign-up links for people an owner or admin invited
- signups.py      self-service sign-up: a new company and its first admin, after the email is confirmed
- emails.py       sending invitation, sign-up confirmation and password reset links by email (SMTP, when configured)
- resets.py       forgotten passwords: single-use reset links
- ratelimit.py    limits per network (IP address) for failed sign-ins, reset requests and sign-ups
- companies.py    creating and changing companies
- audit.py        filling created_by / updated_by

Nothing here knows about HTTP: views in apps/accounts/views/auth.py turn these results into cookies and responses.
"""

from common.exceptions import AuthError as AuthError  # defined in common so the error handler needs no app import
