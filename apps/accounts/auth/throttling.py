"""Limits on how fast one person or one network can call the costly or sensitive endpoints (DRF throttling).

A view opts in with @throttled("<scope>") placed above @api_view; the rates per scope are in REST_FRAMEWORK's
DEFAULT_THROTTLE_RATES (config/settings/base.py). Only writes count: reading a list never uses up the allowance.

- Signed in: counted per person. Not signed in (sign-in, sign-up, password reset): per network, by a keyed hash of
  the IP address, so the address itself is never kept.
- The counts live in Django's cache (memory of each server process), so they are per process and reset on restart.
  They stop bursts; the lasting limits are elsewhere (apps/accounts/services/ratelimit.py for sign-in, the daily AI
  caps in apps/ai/services/usage.py, the LinkedIn budget in apps/linkedin_connect/services/usage.py).
"""

import hashlib
import hmac

from rest_framework.permissions import SAFE_METHODS
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.auth.client_ip import client_ip
from common.conf import jwt_signing_key


class WriteThrottle(ScopedRateThrottle):
    def allow_request(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return super().allow_request(request, view)

    def get_ident(self, request):
        ip = client_ip(request._request)
        return hmac.new(jwt_signing_key().encode(), f"throttle:{ip}".encode(), hashlib.sha256).hexdigest()


def throttled(scope: str):
    """Limit a DRF function view to the rate of `scope`. Put it above @api_view (it marks the view class)."""

    def mark(view):
        view.cls.throttle_classes = [WriteThrottle]
        view.cls.throttle_scope = scope
        return view

    return mark
