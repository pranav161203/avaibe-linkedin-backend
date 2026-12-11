"""People: roles, sign-up details and their limits."""

# Two roles per company. The super admin (shown as "Owner") is the one person companies.super_admin_id points at;
# everyone else in the company is an admin. Super admin only: inviting and removing admins, adding LinkedIn pages,
# company settings and setup, and handing the role over.
ROLES = ["admin", "superadmin"]
ROLE_LABELS = {"admin": "Admin", "superadmin": "Owner"}

# "custom" lets the person type their own (users.gender_custom)
GENDERS = ["female", "male", "custom"]
MIN_SIGNUP_AGE = 16

NAME_MAX_LENGTH = 100  # first name, surname
# Longest password accepted (the frontend has the same limit, src/lib/password.ts). 64 is the length NIST says a system
# must at least allow, so password managers and passphrases fit; the cap stops a huge input from being used to slow
# the server's Argon2 hashing down. The minimum is 8 (config/settings/base.py, AUTH_PASSWORD_VALIDATORS).
PASSWORD_MAX_LENGTH = 64
