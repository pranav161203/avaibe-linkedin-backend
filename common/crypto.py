"""Encrypts LinkedIn tokens at rest, so a copy of the database doesn't expose them. The key is TOKEN_ENCRYPTION_KEY
(a Fernet key); changing it makes stored tokens unreadable, and the page has to be connected again."""

from cryptography.fernet import Fernet, InvalidToken

from common.conf import linkedin_settings


class TokenKeyError(RuntimeError):
    pass


def _fernet() -> Fernet:
    key = linkedin_settings()[2]
    if not key:
        raise TokenKeyError("TOKEN_ENCRYPTION_KEY is not set")
    try:
        return Fernet(key.encode())
    except ValueError as e:
        raise TokenKeyError("TOKEN_ENCRYPTION_KEY is not a valid Fernet key") from e


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as e:
        raise TokenKeyError("A stored token can't be read (was TOKEN_ENCRYPTION_KEY changed?)") from e
