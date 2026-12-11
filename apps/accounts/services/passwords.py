"""Password rules and storage.

Passwords are never encrypted (encryption can be reversed by whoever holds the key). They are hashed one way with
Argon2id and a random salt per password, through Django's hasher (settings.PASSWORD_HASHERS). Checking a password
hashes what was typed and compares in constant time. The plain password is never logged or stored.
"""

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from apps.accounts.services import AuthError
from core.models import User

MAX_LENGTH = 128  # Argon2 accepts longer, but a cap stops someone sending megabytes to hash


class LetterAndNumberValidator:
    """A password needs at least one letter and one number (settings.AUTH_PASSWORD_VALIDATORS)."""

    def validate(self, password: str, user=None) -> None:
        if not (any(c.isalpha() for c in password) and any(c.isdigit() for c in password)):
            raise ValidationError("Password must include both letters and numbers.", code="password_letter_and_number")

    def get_help_text(self) -> str:
        return "Your password must include both letters and numbers."


def check_rules(password: str, user: User | None = None) -> None:
    """Raise AuthError("weak_password") with every rule it breaks (length, letters and numbers, like the name or email)."""
    if len(password) > MAX_LENGTH:
        raise AuthError("weak_password", f"Password must be {MAX_LENGTH} characters or fewer")
    try:
        validate_password(password, user=user)
    except ValidationError as e:
        raise AuthError("weak_password", " ".join(e.messages)) from e


def set_password(user: User, password: str) -> None:
    """Validate and store a new password (as a hash). Does not save other fields."""
    check_rules(password, user)
    user.set_password(password)
