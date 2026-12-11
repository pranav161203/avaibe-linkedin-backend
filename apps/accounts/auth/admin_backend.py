"""The login of the database screens (/admin): staff only, with the same protections as the app's sign-in (the lock
after repeated wrong passwords and the limit per network), so it can't be used to guess passwords without limit."""

from django.contrib.auth.backends import ModelBackend

from apps.accounts.auth.client_ip import client_ip
from apps.accounts.services import AuthError, signin


class AdminSignInBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if request is None or not username:
            return None
        try:
            user = signin.verify(username, password or "", client_ip(request))
        except AuthError:
            return None  # the admin form shows its own "please enter a correct email and password"
        return user if user.is_staff else None
