from fastapi import APIRouter, Body, Query
from fastapi.responses import StreamingResponse
import json
import time


def queue_action(agent, body: dict) -> dict:
    """Submit an action to the arbiter; also called directly by neighbours in the same process."""
    if not hasattr(agent, "action_arbiter") or agent.action_arbiter is None:
        return {"ok": False, "error": "action arbiter not available"}

    from ..services.action_arbiter import ActionRequest

    return agent.action_arbiter.submit(
        ActionRequest(
            type=str(body.get("type", "")).strip(),
            source=str(body.get("source", "agent_core")).strip(),
            priority=int(body.get("priority", 50)),
            ttl_ms=int(body.get("ttl_ms", 5000)),
            payload=body.get("payload", {}),
        )
    )


def push_event(agent, body: dict) -> dict:
    """Tell the agent about an event; also called directly by neighbours in the same process."""
    if not hasattr(agent, "action_arbiter") or agent.action_arbiter is None:
        return {"ok": False, "error": "action arbiter not available"}
    from ..services.action_arbiter import ActionPriority, ActionRequest

    event_type = str(body.get("type", "")).strip().lower()
    payload = body.get("payload", {}) if isinstance(body.get("payload", {}), dict) else {}
    source, priority = {
        "hazard_detected": ("safety", ActionPriority.SAFETY),
        "owner_follow_intent": ("owner_follow", ActionPriority.OWNER_FOLLOW),
        "new_person_seen": ("vlm_bridge", ActionPriority.VLM_INTEREST),
        "idle_comment_request": ("autonomy", ActionPriority.AUTONOMY_IDLE),
    }.get(event_type, ("autonomy", ActionPriority.AUTONOMY_IDLE))
    req = ActionRequest(
        type="notification",
        source=source,
        priority=int(priority),
        ttl_ms=2000,
        cooldown_key=f"event:{event_type}",
        payload={"event_type": event_type, **payload},
    )
    return {"ok": True, "result": agent.action_arbiter.submit(req)}


def get_actions_router(agent) -> APIRouter:
    router = APIRouter(tags=["agent-actions"])

    @router.get("/actions/status")
    def actions_status():
        if not hasattr(agent, 'action_arbiter') or agent.action_arbiter is None:
            return {"ok": False, "error": "action arbiter not available"}
        status = agent.action_arbiter.get_exclusive_status()
        return {
            "ok": True,
            "exclusive_locks": status,
            "vision_arbiter": agent.vision_arbiter.status() if hasattr(agent, "vision_arbiter") else {},
            "expression_arbiter": agent.expression_arbiter.status() if hasattr(agent, "expression_arbiter") else {},
            "speech": agent.speech_arbiter.get_status() if hasattr(agent, "speech_arbiter") else {},
        }

    @router.get("/arbiters/status")
    def arbiters_status():
        pm = getattr(agent, "progress_manager", None)
        if pm is None or not hasattr(pm, "arbiter_snapshot"):
            return {"ok": False, "error": "progress_manager unavailable"}
        snapshot = pm.arbiter_snapshot()
        return {"ok": True, **snapshot}

    @router.get("/arbiters/stream")
    def arbiters_stream(interval_s: float = Query(1.0, ge=0.2, le=10.0)):
        pm = getattr(agent, "progress_manager", None)
        if pm is None or not hasattr(pm, "arbiter_snapshot"):
            return {"ok": False, "error": "progress_manager unavailable"}

        def gen():
            yield f"data: {json.dumps({'type': 'arbiter_status', 'snapshot': pm.arbiter_snapshot()}, default=str)}\n\n"
            while True:
                time.sleep(max(0.2, float(interval_s)))
                try:
                    payload = {"type": "arbiter_status", "snapshot": pm.arbiter_snapshot()}
                    yield f"data: {json.dumps(payload, default=str)}\n\n"
                except GeneratorExit:
                    break
                except Exception as exc:
                    yield f"data: {json.dumps({'type': 'error', 'error': str(exc)})}\n\n"
                    break

        return StreamingResponse(gen(), media_type="text/event-stream")

    @router.post("/actions/queue")
    def actions_queue(body: dict = Body(...)):
        return queue_action(agent, body)

    @router.post("/actions/cancel")
    def actions_cancel(action_id: str = Body(embed=True)):
        if not hasattr(agent, 'action_arbiter') or agent.action_arbiter is None:
            return {"ok": False, "error": "action arbiter not available"}
        cancelled = agent.action_arbiter.cancel(action_id)
        return {"ok": cancelled, "action_id": action_id}

    @router.post("/progress")
    def progress_push(body: dict = Body(...)):
        if not hasattr(agent, 'progress_manager') or agent.progress_manager is None:
            return {"ok": False, "error": "progress manager not available"}
        try:
            agent.progress_manager.on_progress_event(dict(body))
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @router.post("/events")
    def events_push(body: dict = Body(...)):
        return push_event(agent, body)

    @router.get("/progress/latest")
    def progress_latest():
        if not hasattr(agent, 'progress_manager') or agent.progress_manager is None:
            return {"available": False, "progress": None}
        latest = agent.progress_manager.get_latest_event() if hasattr(agent.progress_manager, "get_latest_event") else {}
        if not latest:
            return {"available": False, "progress": None}
        return {"available": True, "progress": latest}

    return router
