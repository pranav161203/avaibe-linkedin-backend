"""Small helpers shared by the API views: errors, request validation, response shape.

Errors keep the shape the React app expects: {"detail": "..."} with an HTTP status.
Request bodies are validated with DRF serializers (422 on invalid input, see params.validate).
An AuthError raised by a service (common/exceptions.py, raised from apps/accounts/services) becomes its own status and message here, so views don't
catch it themselves.
"""

from rest_framework import status
from rest_framework.exceptions import APIException, Throttled
from rest_framework.response import Response

from common.exceptions import AuthError


class ApiError(APIException):
    def __init__(self, status_code: int, detail):
        self.status_code = status_code
        super().__init__(detail)
        # APIException wraps strings/lists; keep plain structures for the client
        self.detail = detail


def fail(status_code: int, detail) -> None:
    raise ApiError(status_code, detail)


def exception_handler(exc, context):
    # Imported here, not at the top: rest_framework.views loads DRF's settings, which import our authentication class,
    # which (through the market profile and common.params) imports this module, a cycle when DRF is loaded first.
    from rest_framework.views import exception_handler as drf_exception_handler

    if isinstance(exc, AuthError):
        return Response({"detail": exc.message, "code": exc.code}, status=exc.status)
    if isinstance(exc, Throttled):
        wait = f" in {int(exc.wait) + 1} seconds" if exc.wait is not None else " in a minute"
        exc.detail = f"Too many requests. Try again{wait}."
    resp = drf_exception_handler(exc, context)
    if resp is not None and isinstance(exc, ApiError):
        resp.data = {"detail": exc.detail}
    elif resp is not None and isinstance(resp.data, dict) and "detail" in resp.data:
        resp.data = {"detail": str(resp.data["detail"])}
    return resp


NO_CONTENT = status.HTTP_204_NO_CONTENT
