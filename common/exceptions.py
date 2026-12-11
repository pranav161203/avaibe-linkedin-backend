"""Errors that services raise and the API turns into responses (common/errors.py). Plain Python: no Django or DRF
imports, so any layer can raise them."""


class AuthError(Exception):
    """Something about a sign-in, token or invitation is wrong. `code` is stable (the app and tests match on it),
    the message is safe to show to the person."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
