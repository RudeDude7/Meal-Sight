"""GET/PATCH/DELETE /api/profile — thin proxies onto user_intelligence's
own get_user_profile/update_preferences/remove_preference tools through
the shared MCPClientManager.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from mealsight.api.dependencies import MCPManagerDep
from mealsight.api.mcp_proxy import unwrap_mcp_result
from mealsight.matching.avoid import DISLIKE_NOTE, disliked_names

router = APIRouter(prefix="/api/profile", tags=["profile"])


class PreferenceUpdateRequest(BaseModel):
    preference_type: str
    value: Any


class PreferenceRemoveRequest(BaseModel):
    preference_type: str
    value: str


class DislikeCheckRequest(BaseModel):
    names: list[str] = Field(max_length=300)
    # The browser's own dislikes (they live in the browser, not on the server), added to the saved profile's.
    extra: list[str] = Field(default_factory=list, max_length=60)


@router.post("/dislike-check")
async def dislike_check(body: DislikeCheckRequest, manager: MCPManagerDep) -> dict[str, Any]:
    """Which of these ingredient names the user has marked as a dislike, so every shopping list can say so
    beside the line. One matcher (mealsight.matching.avoid): the one that keeps dislikes out of ranking."""
    profile = unwrap_mcp_result(await manager.call_tool("user_intelligence", "get_user_profile", {}))
    saved = [str(d) for d in profile.get("disliked_ingredients") or [] if d]
    dislikes = [*saved, *[d for d in body.extra if d and d.lower() not in {s.lower() for s in saved}]]
    return {"disliked": disliked_names(dislikes, body.names) if dislikes else [], "note": DISLIKE_NOTE}


@router.get("")
async def get_profile(manager: MCPManagerDep) -> dict[str, Any]:
    result = await manager.call_tool("user_intelligence", "get_user_profile", {})
    return unwrap_mcp_result(result)


@router.patch("")
async def update_profile(body: PreferenceUpdateRequest, manager: MCPManagerDep) -> dict[str, Any]:
    arguments = {"preference_type": body.preference_type, "value": body.value}
    result = await manager.call_tool("user_intelligence", "update_preferences", arguments)
    return unwrap_mcp_result(result)


@router.delete("")
async def remove_profile_preference(body: PreferenceRemoveRequest, manager: MCPManagerDep) -> dict[str, Any]:
    """Removes one entry from dietary_restrictions or disliked_ingredients
    — the only additive fields, and the only ones this can shrink.
    remove_preference is a no-op (returns the profile unchanged), not an
    error, when value isn't currently present."""
    arguments = {"preference_type": body.preference_type, "value": body.value}
    result = await manager.call_tool("user_intelligence", "remove_preference", arguments)
    return unwrap_mcp_result(result)
