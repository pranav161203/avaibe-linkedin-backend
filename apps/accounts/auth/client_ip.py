"""The visitor's IP address, for limits per network.

Behind a proxy (Render), the direct address is the proxy's, and the visitor's is in X-Forwarded-For. Each proxy
appends the address it received the request from, so with TRUSTED_PROXY_COUNT proxies the visitor is that many
entries from the right. Entries further left were written by the visitor and can't be trusted."""

import logging

from common.conf import TRUSTED_PROXY_COUNT

log = logging.getLogger("auth")
_warned = False


def client_ip(request) -> str:
    direct = request.META.get("REMOTE_ADDR", "") or ""
    if TRUSTED_PROXY_COUNT <= 0:
        return direct
    chain = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
    if len(chain) < TRUSTED_PROXY_COUNT:
        global _warned
        if not _warned:  # misconfigured: say so once rather than on every request
            log.warning("TRUSTED_PROXY_COUNT=%s but X-Forwarded-For has %s entries; using the direct address", TRUSTED_PROXY_COUNT, len(chain))
            _warned = True
        return direct
    return chain[-TRUSTED_PROXY_COUNT]
