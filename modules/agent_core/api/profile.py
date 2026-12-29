from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Query

from modules.agent_core.services.realtime_profile import active, profiles, switch


def get_profile_router(agent) -> APIRouter:
    router = APIRouter(tags=["agent-profile"])

    @router.get("/profile")
    def get_profile() -> Dict[str, Any]:
        known, now = profiles(agent.config), active(agent.config)
        return {"ok": True, "active": now, "modes": list(known), "settings": known.get(now, {})}

    @router.post("/profile/switch")
    def switch_profile(
        mode: Optional[str] = Body(default=None, embed=True),
        mode_q: Optional[str] = Query(default=None, alias="mode"),
    ) -> Dict[str, Any]:
        return switch(agent, mode if mode is not None else mode_q)

    return router
