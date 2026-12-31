"""POST /api/recommend and GET /api/recommend/{session_id} — start a
recommendation as a background task and let the caller poll for it,
which is what makes this API usable before the next session's WebSocket
streaming exists at all.

Validation reuses mealsight.perception.validation's own validate_image/
validate_audio/validate_text directly — the exact same checks perceive
(agent node 2) already runs before ever spending a real provider call,
so a bad upload is rejected here, at the API boundary, before an agent
run even starts, not duplicated as a second, parallel set of rules that
could quietly drift from the first.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Form, Request, UploadFile
from pydantic import BaseModel, Field, ValidationError

from mealsight.agent.explore_context import build_explore_context
from mealsight.agent.mcp_client import MCPClientManager, ServiceUnavailable
from mealsight.agent.runner import run_recommendation
from mealsight.agent.state import MealSightState
from mealsight.api.dependencies import MCPManagerDep, RateLimiterDep, SessionsDep
from mealsight.api.errors import APIError, describe_validation_errors
from mealsight.api.sessions import RecommendationSession, SessionStore
from mealsight.config.settings import settings
from mealsight.db import get_recipe_db
from mealsight.matching.explore import MAX_TICKED, ExploreContext, explore
from mealsight.pantry.expiry import ExpiryInputError, resolve_timezone
from mealsight.perception.validation import (
    BYTES_PER_MB,
    AudioValidationError,
    ImageValidationError,
    TextValidationError,
    validate_audio,
    validate_image,
    validate_text,
)
from mealsight.user_intelligence.client_profile import ClientProfile
from mealsight.utils.images import normalize_image
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.api.recommend")

router = APIRouter(prefix="/api/recommend", tags=["recommend"])

# Every field the request also carries a real max size for locally
# (max_image_size_mb, the audio validator's own 25MB Groq limit, and
# max_text_length) — this is the CONTENT-LENGTH gate checked before any
# of the body is actually read into memory, deliberately looser than
# the sum of those individual limits (form-encoding overhead, field
# boundaries) so a genuinely oversized upload is still rejected before
# ever touching request.form(), without the gate itself being so tight
# it rejects a legitimate, fully within-limits multipart body.
_MAX_AUDIO_MB = 25
MAX_REQUEST_BYTES = int((settings.max_image_size_mb + _MAX_AUDIO_MB + 1) * BYTES_PER_MB)

# Public fields of MealSightState a client should actually see — never
# the raw perception objects (VisionPerception etc.), which aren't
# JSON-serializable and were never meant to leave the graph.
_RESULT_FIELDS = (
    "unified_request",
    "final_response",
    "top_recommendation",
    "scaled_recipe",
    "grocery_list",
    "closest_recipe",
    "nutrition_info",
    "processing_trace",
    "stream_messages",
    "matched_ingredients",
    "sufficiency",
    "substitutions",
    "waste_candidates",
    "pantry_update",
    "service_notices",
    "request_notes",
    "escape_alternative",
)


class RecommendationAccepted(BaseModel):
    session_id: str
    status: str
    websocket_url: str


def _reject_oversized(request: Request) -> None:
    content_length = request.headers.get("content-length")
    if content_length is not None and int(content_length) > MAX_REQUEST_BYTES:
        raise APIError(
            413,
            "payload_too_large",
            f"Request body is {int(content_length) / BYTES_PER_MB:.1f}MB, over the "
            f"{MAX_REQUEST_BYTES / BYTES_PER_MB:.0f}MB limit.",
        )


def _parse_client_profile(raw: str | None) -> dict[str, Any] | None:
    """The browser's own preferences, sent as a JSON form field. Rejected loudly when malformed or when it
    names a restriction the system does not know, so a safety rule is never dropped without the caller
    learning of it."""
    if not raw or not raw.strip():
        return None
    try:
        parsed = ClientProfile.model_validate(json.loads(raw))
    except ValidationError as exc:
        raise APIError(
            400,
            "invalid_profile",
            "The preferences sent with this request are not valid. "
            + describe_validation_errors(exc.errors()),
        ) from exc
    except (ValueError, TypeError) as exc:  # not JSON at all
        raise APIError(
            400, "invalid_profile", "The preferences sent with this request could not be read."
        ) from exc
    return None if parsed.is_empty() else parsed.model_dump()


def _serialize_result(final_state: MealSightState) -> dict[str, object]:
    result: dict[str, object] = {}
    for field in _RESULT_FIELDS:
        if field in final_state:
            value = final_state[field]  # type: ignore[literal-required]
            # UnifiedMealRequest is a pydantic model (what the system understood from the request); the raw
            # perception objects stay out. It holds no transcript, bytes or other visitor's data.
            result[field] = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    if final_state.get("terminal"):
        # Refused: nothing the user sent could be used. A reason, never a recommendation.
        result["refusal"] = final_state.get("terminal_reason") or "Nothing you sent could be used."
    # What the page needs to say honestly where the pantry stands: how much it holds, how many candidates
    # were cookable, and which salt/pepper/oil lines the chosen (or closest) recipe only counted because
    # kitchens are assumed to have them.
    result["pantry_count"] = len(final_state.get("pantry_items") or [])
    candidates = final_state.get("matched_recipes") or []
    result["cookable_count"] = sum(1 for c in candidates if c.get("can_cook"))
    chosen = (final_state.get("top_recommendation") or {}).get("recipe_id") or (
        final_state.get("closest_recipe") or {}
    ).get("recipe_id")
    result["assumed_staples"] = next(
        (list(c.get("assumed_staples") or []) for c in candidates if chosen and c.get("recipe_id") == chosen),
        [],
    )
    explore_context = build_explore_context(final_state)
    if explore_context is not None:
        result["explore"] = explore_context
    top_recommendation = final_state.get("top_recommendation")
    if top_recommendation is not None and top_recommendation.get("available"):
        # Flattened here (rather than making the frontend reach into
        # top_recommendation itself) specifically so mealsight.api.
        # routers.cook has one obvious, stable field to read recipe_id
        # from — the same reason matched_ingredients (above) is its own
        # top-level field rather than nested inside scaled_recipe.
        result["recipe_id"] = top_recommendation.get("recipe_id")
    return result


async def _run_in_background(
    session_id: str,
    manager: MCPClientManager,
    sessions: SessionStore,
    image_bytes: bytes | None,
    audio_bytes: bytes | None,
    text_input: str | None,
    client_profile: dict[str, Any] | None = None,
    timezone: str | None = None,
) -> None:
    session = sessions.get(session_id)
    stream = session.stream if session is not None else None
    sessions.mark_running(session_id, session_id)
    try:
        final_state = await run_recommendation(
            image_bytes=image_bytes,
            audio_bytes=audio_bytes,
            text_input=text_input,
            manager=manager,
            trace_id=session_id,
            stream=stream,
            client_profile=client_profile,
            timezone=timezone,
        )
        result = _serialize_result(final_state)
        sessions.mark_complete(session_id, result)
        if stream is not None:
            stream.emit("complete", result=result)
    except ServiceUnavailable as exc:
        # A service the answer depends on could not be reached. Say so; present no answer built on nothing.
        logger.error(
            "recommend_service_unavailable", server=exc.server, detail=exc.detail, session_id=session_id
        )
        sessions.mark_failed(session_id, str(exc), code="service_unavailable")
        if stream is not None:
            stream.emit("error", code="service_unavailable", message=str(exc))
    except Exception:
        logger.error("recommend_background_task_failed", exc_info=True, session_id=session_id)
        error_message = "The recommendation failed unexpectedly."
        sessions.mark_failed(session_id, error_message)
        if stream is not None:
            stream.emit("error", code="internal_error", message=error_message)


@router.post("", status_code=202, response_model=RecommendationAccepted)
async def start_recommendation(
    request: Request,
    manager: MCPManagerDep,
    sessions: SessionsDep,
    rate_limiter: RateLimiterDep,
    text: str | None = Form(default=None),
    image: UploadFile | None = None,
    audio: UploadFile | None = None,
    profile: str | None = Form(default=None),
    timezone: str | None = Form(default=None),
) -> RecommendationAccepted:
    client_ip = request.client.host if request.client else "unknown"
    # The slot is taken first (so a burst of valid requests is really limited) and handed back if the request
    # is refused below: someone who mistypes three uploads must not be locked out of the app for it.
    with rate_limiter.admitted(
        client_ip,
        too_many=f"Too many recommendations submitted — limit is "
        f"{settings.max_submissions_per_minute} per minute per client.",
    ):
        _reject_oversized(request)

        image_bytes = await image.read() if image is not None else None
        audio_bytes = await audio.read() if audio is not None else None
        text_input = text if text and text.strip() else None

        # A file that arrived but holds nothing is not "no input": say what happened to the file.
        if image is not None and image.filename and not image_bytes:
            raise APIError(400, "empty_image", "The photo you sent is empty (0 bytes). Choose it again.")
        if audio is not None and audio.filename and not audio_bytes:
            raise APIError(
                400, "empty_audio", "The voice memo you sent is empty (0 bytes). Record or choose it again."
            )

        if image_bytes:
            try:
                validate_image(image_bytes)
            except ImageValidationError as exc:
                raise APIError(400, "invalid_image", str(exc)) from exc
            # An iPhone MPO becomes its primary frame as plain JPEG here, once, so every later stage (the
            # graph state, the vision call) handles single-frame bytes and never the multi-frame container.
            image_bytes = normalize_image(image_bytes)
        if audio_bytes:
            try:
                validate_audio(audio_bytes)
            except AudioValidationError as exc:
                raise APIError(400, "invalid_audio", str(exc)) from exc
        if text_input:
            try:
                validate_text(text_input)
            except TextValidationError as exc:
                raise APIError(400, "invalid_text", str(exc)) from exc

        if not image_bytes and not audio_bytes and not text_input:
            raise APIError(400, "no_input_provided", "Provide at least one of image, audio, or text.")

        client_profile = _parse_client_profile(profile)
        if timezone:
            try:
                resolve_timezone(timezone)
            except ExpiryInputError as exc:
                raise APIError(400, "invalid_timezone", str(exc)) from exc

    session = sessions.create()

    asyncio.create_task(
        _run_in_background(
            session.session_id,
            manager,
            sessions,
            image_bytes,
            audio_bytes,
            text_input,
            client_profile,
            timezone or None,
        )
    )

    return RecommendationAccepted(
        session_id=session.session_id,
        status=session.status,
        websocket_url=f"/ws/{session.session_id}",
    )


class ExploreRequest(BaseModel):
    """The `explore` block of a no-cookable result, plus the ingredients the user has ticked."""

    explore: ExploreContext
    ticked: list[str] = Field(default_factory=list, max_length=MAX_TICKED)


@router.post("/explore")
async def explore_what_if(body: ExploreRequest) -> dict[str, Any]:
    """Re-matches the result's shortlist against the pantry plus the ticked ingredients.

    Entirely local and deterministic (the same matcher the recommendation used; no model call), and it writes
    nothing: ticking is hypothetical. Constraints are re-enforced here, so a ticked ingredient that breaks a
    restriction comes back in `dropped_ticks` with the reason."""
    result = await explore(get_recipe_db(), body.explore, body.ticked)
    return result.model_dump(mode="json")


@router.get("/{session_id}")
async def get_recommendation(session_id: str, sessions: SessionsDep) -> dict[str, object]:
    session: RecommendationSession | None = sessions.get(session_id)
    if session is None:
        raise APIError(404, "not_found", f"No recommendation session found with id {session_id!r}.")

    body: dict[str, object] = {"session_id": session.session_id, "status": session.status}
    if session.result is not None:
        body["result"] = session.result
    if session.error is not None:
        body["error"] = session.error
    return body
