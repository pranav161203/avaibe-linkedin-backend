"""Reading request input: JSON bodies validated with DRF serializers (422 with field errors) and query parameters."""

from common.errors import fail


def flatten_errors(errors, loc: list | None = None) -> list[dict]:
    """DRF's nested error dict as the [{"loc": [...], "msg": "..."}] list the React app reads."""
    loc = loc or []
    if isinstance(errors, dict):
        return [e for k, v in errors.items() for e in flatten_errors(v, [*loc, k] if k != "non_field_errors" else loc)]
    if isinstance(errors, list):
        if all(not isinstance(x, (dict, list)) for x in errors):
            return [{"loc": loc, "msg": str(x)} for x in errors]
        return [e for i, v in enumerate(errors) for e in flatten_errors(v, [*loc, i])]
    return [{"loc": loc, "msg": str(errors)}]


def validate(serializer_class, data, **kwargs) -> dict:
    """Validate a request body with a DRF serializer and return its validated data; 422 with field errors in the
    shape the React app reads ([{"loc": [...], "msg": "..."}]) if invalid."""
    if not isinstance(data, dict):
        fail(422, "Expected a JSON object")
    s = serializer_class(data=data, **kwargs)
    if not s.is_valid():
        fail(422, flatten_errors(s.errors, []))
    return s.validated_data


def int_param(request, name: str, default: int | None = None, required: bool = False) -> int | None:
    raw = request.query_params.get(name)
    if raw in (None, ""):
        if required:
            fail(422, f"Missing required parameter: {name}")
        return default
    try:
        return int(raw)
    except ValueError:
        fail(422, f"{name} must be a number")


def choice_param(request, name: str, options: set[str] | list[str], default: str) -> str:
    v = request.query_params.get(name, default)
    if v not in options:
        fail(422, f"{name} must be one of: {', '.join(sorted(options))}")
    return v
