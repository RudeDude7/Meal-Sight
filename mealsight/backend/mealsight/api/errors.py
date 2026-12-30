"""A single, consistent error envelope for every error response this
API returns — {"code", "message", "trace_id"} — plus APIError, the one
exception every route in this package should raise for an expected,
named failure (a validation problem, a 404, an upstream MCP failure),
and register_error_handlers, which also converts FastAPI's own
RequestValidationError and any genuinely unexpected exception into the
identical shape. A raw traceback never reaches a client either way —
an unexpected exception is logged in full server-side (exc_info=True)
and reported to the caller as a generic "internal_error" message only.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from mealsight.agent.mcp_client import ServiceUnavailable
from mealsight.utils.logging import current_trace_id, get_logger

logger = get_logger("mealsight.api.errors")


class APIError(Exception):
    """Raise this for any expected, named API failure. status_code is a
    real HTTP status; code is the machine-readable identifier a client
    can branch on (e.g. "not_found", "validation_error",
    "rate_limited"); message is the human-readable explanation."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers
        self.details = details or {}


def _field_label(loc: Iterable[Any]) -> str:
    """The name a person would use for the field an error is about ("servings", "start date"): the last
    named part of its location, with underscores read as spaces. Nothing about where in the request it sat."""
    names = [str(part) for part in loc if isinstance(part, str) and part not in ("body", "query", "path")]
    return names[-1].replace("_", " ") if names else ""


def _problem(error: Mapping[str, Any]) -> str:
    """One validation error in a person's words. Reads only the kind of error and its limits: never the
    value that was sent (it can be enormous, or someone else's text), the model it was checked against, or a
    link."""
    kind = str(error.get("type", ""))
    ctx = error.get("ctx") or {}
    label = _field_label(error.get("loc") or ())
    subject = label or "The request"
    if kind == "json_invalid":
        return "The request could not be read."
    if kind == "missing":
        return f"{subject} is required." if label else "Nothing was sent."
    if kind == "model_attributes_type" and not label:
        return "The request was not in the expected form."
    if kind in ("string_too_long", "too_long"):
        unit = "characters" if kind == "string_too_long" else "entries"
        return f"{subject} is too long (at most {ctx.get('max_length')} {unit})."
    if kind in ("string_too_short", "too_short"):
        return f"{subject} is too short (at least {ctx.get('min_length')})."
    for name, bound, words in (
        ("greater_than_equal", "ge", "must be at least"),
        ("less_than_equal", "le", "must be at most"),
        ("greater_than", "gt", "must be more than"),
        ("less_than", "lt", "must be less than"),
    ):
        if kind == name:
            return f"{subject} {words} {ctx.get(bound)}."
    if kind == "value_error":
        # A rule MealSight wrote itself raised this: its own sentence is meant to be read.
        text = str(error.get("msg", "")).removeprefix("Value error, ")
        return text if text.endswith((".", "?", "!")) else f"{text}."
    return f"{subject} is not valid." if label else "The request is not valid."


def describe_validation_errors(errors: Iterable[Mapping[str, Any]], limit: int = 3) -> str:
    """What was wrong with a request, for the person who made it: at most `limit` problems, as sentences."""
    problems = list(dict.fromkeys(_problem(e) for e in errors))
    shown = problems[:limit]
    extra = len(problems) - len(shown)
    return " ".join(shown) + (f" (and {extra} more.)" if extra > 0 else "")


def error_envelope(code: str, message: str, **details: Any) -> dict[str, Any]:
    return {"code": code, "message": message, "trace_id": current_trace_id(), **details}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(APIError)
    async def _handle_api_error(request: Request, exc: APIError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_envelope(exc.code, exc.message, **exc.details),
            headers=exc.headers,
        )

    @app.exception_handler(ServiceUnavailable)
    async def _handle_service_unavailable(request: Request, exc: ServiceUnavailable) -> JSONResponse:
        # A service this request needs could not be reached. 503, not a 404 and not an empty 200.
        logger.error("service_unavailable", path=request.url.path, server=exc.server, detail=exc.detail)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=error_envelope("service_unavailable", str(exc), server=exc.server),
            headers={"Retry-After": "5"},
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=error_envelope("validation_error", describe_validation_errors(exc.errors())),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled_exception", exc_info=True, path=request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=error_envelope("internal_error", "An unexpected error occurred."),
        )
